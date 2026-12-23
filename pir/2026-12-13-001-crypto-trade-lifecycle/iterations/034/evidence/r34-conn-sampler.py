#!/usr/bin/env python3
"""Connection sampler used while an r32 evidence run executes (observation only).

Usage: r32-conn-sampler.py <worktree> <output-file> <stop-file> <interval-sec>

It opens no network connection of its own: it only shells out to `ss` and `ip`, and to
`docker network inspect` (which talks to the local Docker unix socket), and it reads /proc.

Every INTERVAL seconds it lists the TCP sockets in ESTABLISHED and SYN-SENT state, resolves the
owning pid and classifies the peer address:

  loopback        127.0.0.0/8 or ::1
  host-interface  an address configured on one of this host's interfaces (e.g. the Docker bridge gateway)
  docker-bridge   inside a subnet of a local Docker network (published-port proxy <-> container)
  link-local      fe80::/10 or 169.254.0.0/16
  EXTERNAL        anything else

A socket belongs to the evidence run when the cwd of its owner, or of any ancestor, lies under the worktree.

Environment (r34):
  R34_SAMPLER_LABEL          title of the summary (default: "r34 clean tree")
  R34_EXPECTED_S             expected source commit S recorded in the log
  R34_SAMPLER_EXPECTED_BASE  optional expected baseline BASE (fail-first runner)
  R34_SAMPLER_OVERLAY        optional overlaid test file summary "path|sha256=..." (fail-first runner)

Every log carries uniform header/footer fields (started, actual HEAD, expected S[/BASE], worktree,
porcelain before/after, full cmd, EXIT, finished).

Limitations, stated on purpose: a connection shorter than the sampling interval can be missed; UDP and DNS
queries are not observed; a published container port is seen from the host side as a docker-proxy socket,
which is never attributed to the run.
"""
import collections
import datetime
import ipaddress
import os
import re
import subprocess
import sys
import time

WT, OUT, STOP, INTERVAL_ARG = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
INTERVAL = float(INTERVAL_ARG)
LABEL = os.environ.get('R34_SAMPLER_LABEL', 'r34 clean tree')
EXPECTED_S = os.environ.get('R34_EXPECTED_S', '(not set)')
EXPECTED_BASE = os.environ.get('R34_SAMPLER_EXPECTED_BASE', '')
OVERLAY = os.environ.get('R34_SAMPLER_OVERLAY', '')
SCRIPT_PATH = os.path.abspath(sys.argv[0])
STARTED = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
OWNER_RE = re.compile(r'\("([^"]+)",pid=(\d+)')
LINK_LOCAL = (ipaddress.ip_network('fe80::/10'), ipaddress.ip_network('169.254.0.0/16'))


def stamp():
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def sh(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True).stdout
    except Exception:
        return ''


def git(args):
    try:
        r = subprocess.run(['git', '-C', WT] + args, capture_output=True, text=True)
        if r.returncode != 0:
            return ''
        return r.stdout
    except Exception:
        return ''


def porcelain():
    # Same rendering as the shell runners: `git status --porcelain | tr '\n' ';'`.
    return git(['status', '--porcelain']).replace('\n', ';')


def actual_head():
    return git(['rev-parse', 'HEAD']).strip() or '?'


def worktree_desc():
    ref = git(['rev-parse', '--abbrev-ref', 'HEAD']).strip()
    kind = 'detached HEAD' if (not ref or ref == 'HEAD') else ('branch %s' % ref)
    target = EXPECTED_BASE if EXPECTED_BASE else EXPECTED_S
    return ('%s (%s worktree given by the runner; created with: git worktree add --detach %s %s)'
            % (WT, kind, WT, target))


def full_cmd():
    env_parts = ['R34_SAMPLER_LABEL=%s' % LABEL, 'R34_EXPECTED_S=%s' % EXPECTED_S]
    if EXPECTED_BASE:
        env_parts.append('R34_SAMPLER_EXPECTED_BASE=%s' % EXPECTED_BASE)
    if OVERLAY:
        env_parts.append('R34_SAMPLER_OVERLAY=%s' % OVERLAY)
    return ' '.join(env_parts + [sys.executable, SCRIPT_PATH, WT, OUT, STOP, INTERVAL_ARG]) + \
        ' (run in the background by the evidence runner; opens no connection of its own)'


def local_addrs():
    addrs = [ipaddress.ip_address('127.0.0.1'), ipaddress.ip_address('::1')]
    for line in sh('ip', '-o', 'addr', 'show').splitlines():
        cols = line.split()
        for i, c in enumerate(cols[:-1]):
            if c in ('inet', 'inet6'):
                try:
                    addrs.append(ipaddress.ip_address(cols[i + 1].split('/')[0]))
                except ValueError:
                    pass
    return addrs


def docker_subnets():
    ids = sh('docker', 'network', 'ls', '-q').split()
    nets = []
    if ids:
        out = sh('docker', 'network', 'inspect', *ids, '--format',
                 '{{range .IPAM.Config}}{{.Subnet}} {{end}}')
        for line in out.splitlines():
            for s in line.split():
                try:
                    nets.append(ipaddress.ip_network(s, strict=False))
                except ValueError:
                    pass
    return nets


def classify(peer, local, docker):
    addr = peer.rsplit(':', 1)[0].strip('[]')
    if addr.startswith('::ffff:'):
        addr = addr[7:]
    try:
        a = ipaddress.ip_address(addr)
    except ValueError:
        return 'unparsed'
    if a.is_loopback:
        return 'loopback'
    if a in local:
        return 'host-interface'
    if any(a in n for n in docker):
        return 'docker-bridge'
    if any(a in n for n in LINK_LOCAL):
        return 'link-local'
    return 'EXTERNAL'


def owner(pid):
    """(owner cwd, belongs_to_run) for a pid, following the ancestor chain."""
    cwd, run, p, seen = '?', False, pid, 0
    while p and p > 1 and seen < 60:
        seen += 1
        try:
            c = os.readlink('/proc/%d/cwd' % p)
        except OSError:
            break
        if p == pid:
            cwd = c
        if c == WT or c.startswith(WT + '/'):
            run = True
            break
        try:
            with open('/proc/%d/stat' % p) as f:
                fields = f.read().rsplit(')', 1)[1].split()
        except (OSError, IndexError):
            break
        p = int(fields[1])
    return cwd, run


def main():
    before_porcelain = porcelain()
    local, docker = [], []
    samples = 0
    run_obs = collections.Counter()
    ext_run = collections.OrderedDict()    # (peer, comm, cwd) -> [n, first, last]; printed in full
    ext_other = collections.OrderedDict()  # comm -> [n, first, last]; peer and cwd are not printed
    error = ''
    try:
        local, docker = local_addrs(), docker_subnets()
        while not os.path.exists(STOP):
            samples += 1
            if samples % 120 == 0:
                local = local_addrs()
            now = stamp()
            out = sh('ss', '-Htnp', 'state', 'established') + sh('ss', '-Htnp', 'state', 'syn-sent')
            for line in out.splitlines():
                cols = line.split()
                if len(cols) < 4:
                    continue
                cls = classify(cols[3], local, docker)
                m = OWNER_RE.search(line)
                pid = int(m.group(2)) if m else 0
                comm = m.group(1) if m else '?'
                cwd, run = owner(pid) if pid else ('?', False)
                if run:
                    run_obs[cls] += 1
                if cls == 'EXTERNAL':
                    key = (cols[3], comm, cwd) if run else comm
                    e = (ext_run if run else ext_other).setdefault(key, [0, now, now])
                    e[0] += 1
                    e[2] = now
            time.sleep(INTERVAL)
    except Exception as exc:  # still write a complete log with EXIT != 0
        error = '%s: %s' % (type(exc).__name__, exc)

    finished = stamp()
    after_porcelain = porcelain()
    head = actual_head()
    bad = sum(n for (n, _, _) in ext_run.values())
    exit_code = 1 if (bad or error) else 0
    with open(OUT, 'a') as f:
        f.write('# %s: TCP connection sampler (observation only; supporting evidence for F-72/F-91)\n' % LABEL)
        f.write('# started %s\n' % STARTED)
        f.write('# git rev-parse HEAD: %s\n' % head)
        f.write('# expected source commit S: %s\n' % EXPECTED_S)
        if EXPECTED_BASE:
            f.write('# expected baseline BASE: %s\n' % EXPECTED_BASE)
        if OVERLAY:
            f.write('# overlaid test files from S (path | sha256): %s\n' % OVERLAY)
        f.write('# worktree: %s\n' % worktree_desc())
        f.write('# git status --porcelain (before): [%s]\n' % before_porcelain)
        f.write('# cmd: %s\n' % full_cmd())
        f.write('# sampling interval: %s s; states: established, syn-sent; peer classes: loopback, host-interface, '
                'docker-bridge, link-local, EXTERNAL\n' % INTERVAL)
        f.write('# host interface addresses seen by the sampler: %d (loopback, the host private address and the '
                'Docker bridge gateway; values omitted) - these count as local, not EXTERNAL\n' % len(set(local)))
        f.write('# docker networks seen by the sampler: %s\n' % ' '.join(str(n) for n in docker))
        f.write('# samples: %d\n' % samples)
        f.write('# sockets owned by processes of the evidence run (owner or an ancestor has its cwd under %s), '
                'observations by peer class: %s\n'
                % (WT, ' '.join('%s=%d' % (k, run_obs[k]) for k in ('loopback', 'host-interface', 'docker-bridge',
                                                                 'link-local', 'EXTERNAL', 'unparsed'))))
        f.write('# EXTERNAL connections owned by processes of the evidence run (peer | owner comm | owner cwd | '
                'observations first..last):\n')
        for (peer, comm, cwd), (n, first, last) in ext_run.items():
            f.write('%s | %s | %s | %d %s..%s\n' % (peer, comm, cwd, n, first, last))
        if not ext_run:
            f.write('(none)\n')
        f.write('# EXTERNAL connections owned by other processes of this host (not the evidence run), by process '
                'name | observations first..last - peer addresses and working directories are omitted on purpose:\n')
        for comm, (n, first, last) in ext_other.items():
            f.write('%s | %d %s..%s\n' % (comm, n, first, last))
        if not ext_other:
            f.write('(none)\n')
        if error:
            f.write('# error in sampler loop: %s\n' % error)
        f.write('# RESULT: %s (%d EXTERNAL observations attributed to a process of the evidence run)\n'
                % ('FAIL' if (bad or error) else 'PASS', bad))
        f.write('# limitations: connections shorter than the sampling interval can be missed; UDP/DNS is not '
                'observed; sockets without a visible owner are recorded with comm "?"\n')
        f.write('# sampler commands: ss -Htnp state established; ss -Htnp state syn-sent; ip -o addr show; '
                'docker network ls -q; docker network inspect <ids> --format ...; /proc/<pid>/cwd; /proc/<pid>/stat\n')
        f.write('# EXIT=%d\n' % exit_code)
        f.write('# git status --porcelain (after): [%s]\n' % after_porcelain)
        f.write('# finished %s\n' % finished)
    return exit_code


if __name__ == '__main__':
    sys.exit(main())

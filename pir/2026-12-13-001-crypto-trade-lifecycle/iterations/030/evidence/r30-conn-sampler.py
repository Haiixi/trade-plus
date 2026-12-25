#!/usr/bin/env python3
"""Connection sampler used while the r30 clean-tree evidence run executes (observation only).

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

WT, OUT, STOP, INTERVAL = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
LABEL = os.environ.get('R30_SAMPLER_LABEL', 'r30 clean tree')   # title of the summary; default = the clean run
OWNER_RE = re.compile(r'\("([^"]+)",pid=(\d+)')
LINK_LOCAL = (ipaddress.ip_network('fe80::/10'), ipaddress.ip_network('169.254.0.0/16'))


def stamp():
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout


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
    local, docker = local_addrs(), docker_subnets()
    samples = 0
    run_obs = collections.Counter()
    ext_run = collections.OrderedDict()    # (peer, comm, cwd) -> [n, first, last]; printed in full
    ext_other = collections.OrderedDict()  # comm -> [n, first, last]; peer and cwd are not printed
    started = stamp()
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
    finished = stamp()
    with open(OUT, 'a') as f:
        f.write('# %s: TCP connection sampler (observation only; supporting evidence for F-72)\n' % LABEL)
        f.write('# started %s\n# finished %s\n' % (started, finished))
        f.write('# cmd: python3 /tmp/r30/r30-conn-sampler.py %s <this file> <stop-flag file> %s '
                '(run in the background by the evidence runner; R30_SAMPLER_LABEL=%s)\n'
                % (WT, INTERVAL, LABEL))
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
        bad = sum(n for (n, _, _) in ext_run.values())
        f.write('# RESULT: %s (%d EXTERNAL observations attributed to a process of the evidence run)\n'
                % ('FAIL' if bad else 'PASS', bad))
        f.write('# limitations: connections shorter than the sampling interval can be missed; UDP/DNS is not '
                'observed; sockets without a visible owner are recorded with comm "?"\n')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())

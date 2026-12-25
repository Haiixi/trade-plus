"""From the repo root, exercise freeze vs enable/disable in an isolated build."""
from pathlib import Path
import shutil
import subprocess
import tempfile

module = Path("tradepulse-bootstrap")
fixture = module / "src/test/java/com/tradepulse/trade/TradeTaskOpeningInterleaveApiTest.java"
source = fixture.read_text()
probe = """
    @org.springframework.test.context.bean.override.mockito.MockitoSpyBean
    private com.tradepulse.trade.service.TradeTaskLock taskLock;

    @Test
    void reviewFreezeAndEnable() throws Exception {
        freezeWithConcurrentSwitch(true);
    }

    @Test
    void reviewFreezeAndDisable() throws Exception {
        freezeWithConcurrentSwitch(false);
    }

    private void freezeWithConcurrentSwitch(boolean startAnother) throws Exception {
        UserContext ctx = newUser();
        String account = createAccount(ctx.token(), "review", "10000");
        String first = seedInstrument("R8A");
        String second = seedInstrument("R8B");
        seedCandle(first, "5m", Instant.now().minusSeconds(86400), 100);
        seedCandle(second, "5m", Instant.now().minusSeconds(86400), 100);
        String running = createTask(ctx.token(), account, seedStrategy(ctx.userId(), first, "5m"),
                first, "5m", "1000", "AUTO");
        String off = createTask(ctx.token(), account, seedStrategy(ctx.userId(), second, "5m"),
                second, "5m", "1000", "AUTO");
        enableTask(ctx.token(), running);
        var selected = new CountDownLatch(1);
        var resume = new CountDownLatch(1);
        var freezingThread = new java.util.concurrent.atomic.AtomicReference<Thread>();
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == freezingThread.get()) {
                selected.countDown();
                if (!resume.await(15, TimeUnit.SECONDS)) throw new AssertionError("probe timeout");
            }
            return call.callRealMethod();
        }).when(taskLock).lock(Mockito.any(TradeTask.class));
        try (var pool = Executors.newFixedThreadPool(2)) {
            var freeze = pool.submit(() -> {
                freezingThread.set(Thread.currentThread());
                freezeAccount(ctx.token(), account);
                return true;
            });
            assertThat(selected.await(10, TimeUnit.SECONDS)).isTrue();
            var change = pool.submit(() -> {
                if (startAnother) enableTask(ctx.token(), off);
                else disableTaskDefault(ctx.token(), running);
                return true;
            });
            try {
                change.get(5, TimeUnit.SECONDS);
                System.out.println("REVIEW switch committed before freeze: startAnother=" + startAnother);
            } catch (java.util.concurrent.TimeoutException waiting) {
                System.out.println("REVIEW switch waiting");
            } finally {
                resume.countDown();
            }
            freeze.get(15, TimeUnit.SECONDS);
            change.get(15, TimeUnit.SECONDS);
        }
        String target = startAnother ? off : running;
        TradeTask frozen = taskByPublicId(target);
        System.out.println("REVIEW frozen: enabled=" + frozen.isEnabled() + " pause=" + frozen.getSuspendedReason());
        unfreezeAccount(ctx.token(), account);
        TradeTask task = taskByPublicId(target);
        System.out.println("REVIEW unfrozen without resume: enabled=" + task.isEnabled()
                + " pause=" + task.getSuspendedReason());
        if (startAnother) {
            Thread.sleep(1100);
            freshCursorAtHead();
            Instant barOpen = Instant.now().minusSeconds(300);
            seedCandle(second, "5m", barOpen, 100);
            signalRepository.save(new Signal(task.getStrategyId(), null, task.getSubscriptionId(),
                    second, "5m", "BUY", BigDecimal.ONE, barOpen,
                    Map.of("stop", "93", "target", "121"), "review", Instant.now()));
            poller.pollOnce();
            var statuses = ordersOfTask(task.getId()).stream().map(Order::getStatus).toList();
            System.out.println("REVIEW without explicit resume orders=" + statuses);
            assertThat(statuses).isEmpty();
            assertThat(task.getSuspendedReason()).isEqualTo("ACCOUNT_FROZEN");
        } else {
            assertThat(task.isEnabled()).isFalse();
            assertThat(task.getSuspendedReason()).isNull();
        }
    }
"""
with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
    work = Path(tmp)
    shutil.copy("pom.xml", work)
    shutil.copytree(module / "src", work / module / "src")
    shutil.copy(module / "pom.xml", work / module)
    (work / fixture).write_text(source.rstrip()[:-1] + probe + "}\n")
    result = subprocess.run(["mvn", "-o", "-q", "-pl", str(module),
        "-Dtest=TradeTaskOpeningInterleaveApiTest", "test"], cwd=work, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    for line in result.stdout.splitlines():
        if line.startswith("REVIEW ") or ("ERROR" in line and "token" not in line.lower() and len(line) < 220):
            print(line)
    raise SystemExit(result.returncode)

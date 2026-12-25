"""Replay the submitted tests and vary only when the legacy account's list is opened."""
from pathlib import Path
import shutil
import subprocess
import tempfile

module = Path("tradepulse-bootstrap")
name = "TradeTaskImportResumeRemovalInterleaveApiTest"
fixture = module / "src/test/java/com/tradepulse/trade" / (name + ".java")
probe = r"""
    @Test
    void reviewNoListAtAll() throws Exception {
        UserContext ctx = newUser();
        String account = createAccount(ctx.token(), "unlisted", "10000");
        String symbol = seedInstrument("OLD");
        LegacyFixture legacy = setUpLegacySubscription(ctx, account, symbol, "5m");
        freezeAccount(ctx.token(), account);
        unfreezeAccount(ctx.token(), account);
        Thread.sleep(1200);
        freshCursorAtHead();
        Instant open = Instant.now().minusSeconds(300);
        seedCandle(symbol, "5m", open, 100);
        signalRepository.save(new Signal(legacy.strategyId(), null, legacy.subscriptionId(), symbol, "5m",
                "BUY", BigDecimal.ONE, open, Map.of("stop", "93", "target", "121"), "review", Instant.now()));
        poller.pollOnce();
        Long accountId = accountByPublicId(account).getId();
        var orders = jdbcTemplate.queryForList(
                "select status, trade_task_id, auto_executed from orders where account_id = ?", accountId);
        System.out.println("REVIEW noList orders=" + orders);
        assertThat(orders).isEmpty();
    }

    @Test
    void reviewListOnlyAfterUnfreeze() throws Exception {
        reviewLateImport(false);
    }

    @Test
    void reviewUnfreezeDuringImport() throws Exception {
        reviewLateImport(true);
    }

    private void reviewLateImport(boolean overlap) throws Exception {
        UserContext ctx = newUser();
        String account = createAccount(ctx.token(), "late", "10000");
        String symbol = seedInstrument("OLD");
        LegacyFixture legacy = setUpLegacySubscription(ctx, account, symbol, "5m");
        freezeAccount(ctx.token(), account);
        MvcResult list;
        if (overlap) {
            var beforeLock = new CountDownLatch(1);
            var release = new CountDownLatch(1);
            var importing = new AtomicReference<Thread>();
            Mockito.doAnswer(call -> {
                if (Thread.currentThread() == importing.get()) {
                    beforeLock.countDown();
                    if (!release.await(15, TimeUnit.SECONDS)) throw new AssertionError("import timeout");
                }
                return call.callRealMethod();
            }).when(accountMembershipLock).lock(Mockito.anyLong());
            try (var pool = Executors.newSingleThreadExecutor()) {
                var future = pool.submit(() -> {
                    importing.set(Thread.currentThread());
                    return listTradeTasks(ctx);
                });
                try {
                    assertThat(beforeLock.await(8, TimeUnit.SECONDS)).isTrue();
                    assertThat(accountByPublicId(account).getStatus()).isEqualTo("FROZEN");
                    unfreezeAccount(ctx.token(), account);
                } finally {
                    release.countDown();
                }
                list = future.get(15, TimeUnit.SECONDS);
            }
        } else {
            unfreezeAccount(ctx.token(), account);
            list = listTradeTasks(ctx);
        }
        assertThat(list.getResponse().getStatus()).isEqualTo(200);
        var items = jsonMapper.readTree(list.getResponse().getContentAsString()).get("items");
        assertThat(items.size()).isEqualTo(1);
        String id = items.get(0).get("publicId").asString();
        TradeTask task = taskByPublicId(id);
        assertThat(task.getSubscriptionId()).isEqualTo(legacy.subscriptionId());
        Thread.sleep(1200);
        sendFreshSignalAndPoll(task, 300);
        var orders = ordersOfTask(task.getId()).stream().map(Order::getStatus).toList();
        System.out.println("REVIEW overlap=" + overlap + " status=" + taskViewStatus(ctx.token(), id)
                + " pause=" + task.getSuspendedReason() + " events=" + eventsByIdAsc(task.getId())
                + " mode=" + executionModeOf(task) + " orders=" + orders);
        assertThat(orders).isEmpty();
        assertThat(task.getSuspendedReason()).isEqualTo("ACCOUNT_FROZEN");
    }

    @Test
    void reviewFreezeLocksBeforeDelete() throws Exception {
        UserContext ctx = newUser();
        String account = createAccount(ctx.token(), "reverse", "10000");
        String id = createEnabledTask(ctx, account, seedInstrument("DEL"), "1000", "AUTO");
        var freezing = new AtomicReference<Thread>();
        var locked = new CountDownLatch(1);
        var deleting = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == freezing.get()) {
                Object result = call.callRealMethod();
                locked.countDown();
                if (!release.await(15, TimeUnit.SECONDS)) throw new AssertionError("freeze timeout");
                return result;
            }
            deleting.countDown();
            return call.callRealMethod();
        }).when(taskLock).lock(Mockito.any(TradeTask.class));
        try (var pool = Executors.newFixedThreadPool(2)) {
            var freeze = pool.submit(() -> {
                freezing.set(Thread.currentThread());
                return freezeRequest(ctx.token(), account);
            });
            assertThat(locked.await(8, TimeUnit.SECONDS)).isTrue();
            var remove = pool.submit(() -> mockMvc.perform(delete("/api/v1/trade-tasks/" + id)
                    .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))).andReturn());
            try {
                assertThat(deleting.await(8, TimeUnit.SECONDS)).isTrue();
                assertStillWaiting(remove, "delete");
            } finally {
                release.countDown();
            }
            int f = freeze.get(15, TimeUnit.SECONDS).getResponse().getStatus();
            int d = remove.get(15, TimeUnit.SECONDS).getResponse().getStatus();
            System.out.println("REVIEW freeze=" + f + " delete=" + d + " account="
                    + accountByPublicId(account).getStatus() + " pause=" + taskByPublicId(id).getSuspendedReason());
            assertThat(f).isEqualTo(200);
            assertThat(d).isEqualTo(409);
            assertThat(accountByPublicId(account).getStatus()).isEqualTo("FROZEN");
            assertThat(taskByPublicId(id).getSuspendedReason()).isEqualTo("ACCOUNT_FROZEN");
        }
    }
"""
with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
    work = Path(tmp)
    shutil.copy("pom.xml", work)
    shutil.copytree(module / "src", work / module / "src")
    shutil.copy(module / "pom.xml", work / module)
    (work / fixture).write_text(fixture.read_text().rstrip()[:-1] + probe + "}\n")
    run = subprocess.run(["mvn", "-o", "-B", "-pl", str(module), "-Dtest=" + name, "test"],
                         cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in run.stdout.splitlines():
        if line.startswith(("REVIEW ", "R10 ")) or "Tests run:" in line or (
                name in line and "ERROR" in line and len(line) < 240):
            print(line)
    raise SystemExit(run.returncode)

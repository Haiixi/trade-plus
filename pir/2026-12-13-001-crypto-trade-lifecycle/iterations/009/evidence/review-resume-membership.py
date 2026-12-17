"""Run from repository root. Extend the submitted fixture only in a temporary copy."""
from pathlib import Path
import shutil
import subprocess
import tempfile

module = Path("tradepulse-bootstrap")
fixture = module / "src/test/java/com/tradepulse/trade/TradeTaskFreezeMembershipInterleaveApiTest.java"
probe = r"""
    @Test
    void reviewLegacySubscriptionImportedDuringFreeze() throws Exception {
        UserContext ctx = newUser();
        String account = createAccount(ctx.token(), "legacy", "10000");
        String symbol = seedInstrument("OLD");
        seedCandle(symbol, "5m", Instant.now().minusSeconds(86400), 100);
        String strategy = seedStrategy(ctx.userId(), symbol, "5m");
        String auth = bearer(ctx.token());
        mockMvc.perform(post("/api/v1/strategy-allocations")
                .header(HttpHeaders.AUTHORIZATION, auth).contentType(MediaType.APPLICATION_JSON)
                .content("{\"accountPublicId\":\"" + account + "\",\"strategyPublicId\":\"" + strategy
                        + "\",\"allocatedAmount\":\"1000\"}")).andExpect(status().isCreated());
        MvcResult sub = mockMvc.perform(post("/api/v1/strategy-subscriptions")
                .header(HttpHeaders.AUTHORIZATION, auth).contentType(MediaType.APPLICATION_JSON)
                .content("{\"strategyPublicId\":\"" + strategy + "\",\"instrumentId\":\"" + symbol
                        + "\",\"interval\":\"5m\"}")).andExpect(status().isCreated()).andReturn();
        mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders
                .patch("/api/v1/strategy-subscriptions/" + jsonField(sub, "publicId"))
                .header(HttpHeaders.AUTHORIZATION, auth).contentType(MediaType.APPLICATION_JSON)
                .content("{\"mode\":\"PAPER\",\"accountPublicId\":\"" + account + "\"}"))
                .andExpect(status().isOk());
        mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders
                .put("/api/v1/execution-modes")
                .header(HttpHeaders.AUTHORIZATION, auth).contentType(MediaType.APPLICATION_JSON)
                .content("{\"accountPublicId\":\"" + account + "\",\"mode\":\"AUTO\",\"acknowledgedRisk\":true}"))
                .andExpect(status().isOk());
        freezeAccount(ctx.token(), account);
        MvcResult list = mockMvc.perform(get("/api/v1/trade-tasks").header(HttpHeaders.AUTHORIZATION, auth))
                .andExpect(status().isOk()).andReturn();
        var items = jsonMapper.readTree(list.getResponse().getContentAsString()).get("items");
        assertThat(items.size()).isEqualTo(1);
        String id = items.get(0).get("publicId").asString();
        TradeTask imported = taskByPublicId(id);
        System.out.println("REVIEW imported=" + imported.getOrigin() + " account=" + accountByPublicId(account).getStatus()
                + " enabled=" + imported.isEnabled() + " pause=" + imported.getSuspendedReason()
                + " mode=" + executionModeOf(imported));
        unfreezeAccount(ctx.token(), account);
        Thread.sleep(1200);
        sendFreshSignalAndPoll(imported, 300);
        var statuses = ordersOfTask(imported.getId()).stream().map(Order::getStatus).toList();
        System.out.println("REVIEW imported without resume status=" + taskViewStatus(ctx.token(), id)
                + " events=" + eventsOfTask(imported.getId()) + " orders=" + statuses);
        assertThat(statuses).isEmpty();
        assertThat(taskByPublicId(id).getSuspendedReason()).isEqualTo("ACCOUNT_FROZEN");
    }

    @Test
    void reviewDisableAfterResumeSelection() throws Exception {
        reviewConcurrentRemoval(false);
    }

    @Test
    void reviewDeleteAfterFreezeSelection() throws Exception {
        reviewConcurrentRemoval(true);
    }

    private void reviewConcurrentRemoval(boolean delete) throws Exception {
        UserContext ctx = newUser();
        String account = createAccount(ctx.token(), "review", "10000");
        String symbol = seedInstrument(delete ? "DEL" : "RS");
        seedCandle(symbol, "5m", Instant.now().minusSeconds(86400), 100);
        String id = createTask(ctx.token(), account, seedStrategy(ctx.userId(), symbol, "5m"),
                symbol, "5m", "1000", "AUTO");
        enableTask(ctx.token(), id);
        if (!delete) {
            freezeAccount(ctx.token(), account);
            unfreezeAccount(ctx.token(), account);
            assertThat(taskByPublicId(id).getSuspendedReason()).isEqualTo("ACCOUNT_FROZEN");
        }
        var selected = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var thread = new AtomicReference<Thread>();
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == thread.get()) {
                selected.countDown();
                if (!release.await(20, TimeUnit.SECONDS)) throw new AssertionError("probe timeout");
            }
            return call.callRealMethod();
        }).when(taskLock).lock(Mockito.any(TradeTask.class));

        try (var pool = Executors.newSingleThreadExecutor()) {
            var pending = pool.submit(() -> {
                thread.set(Thread.currentThread());
                if (delete) return freezeRequest(ctx.token(), account);
                return mockMvc.perform(post("/api/v1/trade-tasks/resume-by-reason")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + account + "\",\"reason\":\"ACCOUNT_FROZEN\"}"))
                        .andReturn();
            });
            try {
                assertThat(selected.await(10, TimeUnit.SECONDS)).isTrue();
                disableTaskDefault(ctx.token(), id);
                TradeTask off = taskByPublicId(id);
                assertThat(off.isEnabled()).isFalse();
                System.out.println("REVIEW delete=" + delete + " disable=200 enabled=" + off.isEnabled()
                        + " pause=" + off.getSuspendedReason() + " sub=" + subscriptionStatusOf(off)
                        + " mode=" + executionModeOf(off));
                if (delete) {
                    mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders
                            .delete("/api/v1/trade-tasks/" + id)
                            .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                            .andExpect(status().isNoContent());
                    System.out.println("REVIEW delete=204");
                }
            } finally {
                release.countDown();
            }
            MvcResult result;
            try {
                result = pending.get(15, TimeUnit.SECONDS);
            } catch (java.util.concurrent.ExecutionException failure) {
                System.out.println("REVIEW delete=" + delete + " account=" + accountByPublicId(account).getStatus());
                for (Throwable cause = failure.getCause(); cause != null; cause = cause.getCause()) {
                    System.out.println("REVIEW " + cause.getClass().getName() + " " + cause.getMessage());
                }
                throw failure;
            }
            int code = result.getResponse().getStatus();
            if (delete) {
                System.out.println("REVIEW freeze=" + code + " account=" + accountByPublicId(account).getStatus()
                        + " exception=" + result.getResolvedException());
                assertThat(code).isEqualTo(200);
                assertThat(accountByPublicId(account).getStatus()).isEqualTo("FROZEN");
                return;
            }
            var body = jsonMapper.readTree(result.getResponse().getContentAsString());
            TradeTask task = taskByPublicId(id);
            System.out.println("REVIEW batch=" + code + " resumed=" + body.get("resumed")
                    + " enabled=" + task.isEnabled() + " pause=" + task.getSuspendedReason()
                    + " sub=" + subscriptionStatusOf(task) + " mode=" + executionModeOf(task)
                    + " logs=" + eventsOfTask(task.getId()));
            Thread.sleep(1200);
            sendFreshSignalAndPoll(task, 300);
            var statuses = ordersOfTask(task.getId()).stream().map(Order::getStatus).toList();
            System.out.println("REVIEW after disable and pending batch resume orders=" + statuses);
            assertThat(statuses).isEmpty();
            assertThat(task.isEnabled()).isFalse();
            assertThat(body.get("resumed").asInt()).isZero();
        }
    }
"""
with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
    work = Path(tmp)
    shutil.copy("pom.xml", work)
    shutil.copytree(module / "src", work / module / "src")
    shutil.copy(module / "pom.xml", work / module)
    (work / fixture).write_text(fixture.read_text().rstrip()[:-1] + probe + "}\n")
    result = subprocess.run(["mvn", "-o", "-q", "-pl", str(module),
        "-Dtest=TradeTaskFreezeMembershipInterleaveApiTest", "test"], cwd=work,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in result.stdout.splitlines():
        if line.startswith(("REVIEW ", "R9")) or ("ERROR" in line and "token" not in line.lower() and len(line) < 240):
            print(line)
    raise SystemExit(result.returncode)

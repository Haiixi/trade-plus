"""Run from the repository root. Only the temporary Testcontainers fixture is extended."""
from pathlib import Path
import shutil
import subprocess
import tempfile

module = Path("tradepulse-bootstrap")
name = "TradeTaskFreezeLegacyImportCoverageApiTest"
fixture = module / "src/test/java/com/tradepulse/trade" / (name + ".java")
probe = r"""
    @MockitoSpyBean
    private com.tradepulse.position.service.PositionPlanService planService;

    @Test
    void reviewLegacyDispatchWhileSuspended() throws Exception {
        reviewInFlightPlan(false);
    }

    @Test
    void reviewLegacyDispatchAfterResume() throws Exception {
        reviewInFlightPlan(true);
    }

    private void reviewInFlightPlan(boolean resume) throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("OLD");
        String account = createAccount(ctx.token(), "review", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, account, symbol, "5m");
        Long accountId = accountByPublicId(account).getId();
        assertThat(tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId())).isEmpty();
        CountDownLatch ready = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        Mockito.doAnswer(invocation -> {
            ready.countDown();
            if (!release.await(20, TimeUnit.SECONDS)) throw new AssertionError("dispatch timeout");
            return invocation.callRealMethod();
        }).when(planService).autoExecute(Mockito.eq(ctx.userId()), Mockito.anyString());

        freshCursorAtHead();
        Instant open = Instant.now().minusSeconds(300);
        seedCandle(symbol, "5m", open, 100);
        signalRepository.save(new Signal(legacy.strategyId(), null, legacy.subscriptionId(), symbol,
                "5m", "BUY", BigDecimal.ONE, open, Map.of("stop", "93", "target", "121"),
                "review", Instant.now()));
        try (var pool = Executors.newSingleThreadExecutor()) {
            var polling = pool.submit(() -> { poller.pollOnce(); return true; });
            try {
                assertThat(ready.await(10, TimeUnit.SECONDS)).isTrue();
                var plans = jdbcTemplate.queryForList(
                        "select status,trade_task_id,subscription_id from position_plans where account_id=?",
                        accountId);
                assertThat(plans).hasSize(1);
                assertThat(plans.get(0).get("subscription_id")).isEqualTo(legacy.subscriptionId());
                System.out.println("REVIEW resume=" + resume + " before freeze plans=" + plans);
                assertThat(jdbcTemplate.queryForObject("select count(*) from orders where account_id=?",
                        Long.class, accountId)).isZero();
                freezeAccount(ctx.token(), account);
                unfreezeAccount(ctx.token(), account);
                TradeTask paused = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
                assertThat(paused.getSuspendedReason()).isEqualTo("ACCOUNT_FROZEN");
                if (resume) {
                    MvcResult response = resumeByReason(ctx.token(), account);
                    assertThat(response.getResponse().getStatus()).isEqualTo(200);
                    assertThat(jsonMapper.readTree(response.getResponse().getContentAsString())
                            .get("resumed").asInt()).isEqualTo(1);
                }
            } finally {
                release.countDown();
            }
            polling.get(15, TimeUnit.SECONDS);
        }
        TradeTask task = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
        var orders = jdbcTemplate.queryForList(
                "select status,trade_task_id,auto_executed from orders where account_id=?", accountId);
        var plans = jdbcTemplate.queryForList(
                "select status,trade_task_id,subscription_id from position_plans where account_id=?", accountId);
        System.out.println("REVIEW resume=" + resume + " task=" + task.getId()
                + " pause=" + task.getSuspendedReason() + " logs=" + eventsByIdAsc(task.getId())
                + " plans=" + plans + " orders=" + orders);
        assertThat(orders).isEmpty();
    }
"""
with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as temp:
    work = Path(temp)
    shutil.copy("pom.xml", work)
    shutil.copytree(module / "src", work / module / "src")
    shutil.copy(module / "pom.xml", work / module)
    (work / fixture).write_text(fixture.read_text().rstrip()[:-1] + probe + "}\n")
    run = subprocess.run(["mvn", "-o", "-B", "-pl", str(module), "-Dtest=" + name, "test"],
                         cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in run.stdout.splitlines():
        if line.startswith(("REVIEW ", "R11 ")) or "Tests run:" in line or (
                name in line and "ERROR" in line and len(line) < 260):
            print(line)
    raise SystemExit(run.returncode)

"""Run from repo root. Test the submitted code in a disposable Testcontainers build."""
from pathlib import Path
import shutil
import subprocess
import tempfile

module = Path("tradepulse-bootstrap")
fixture = module / "src/test/java/com/tradepulse/trade/TradePlanOpeningGuardApiTest.java"
source = fixture.read_text()


def part(method, end):
    start = source.index("        UserContext ctx", source.index("void " + method))
    return source[start:source.index(end, start)]


race_setup = part("f07_tokenIssuedBeforeDisableIsRejected", "        disableTaskDefault")
reject_setup = part("f08_reExecutingApprovedPlanWithCancelledOrderReturnsConflict",
                    '        mockMvc.perform(post("/api/v1/paper/orders/')
probe = """
    @org.springframework.test.context.bean.override.mockito.MockitoSpyBean
    private com.tradepulse.position.service.TradePlanOpeningGuard observedGuard;

    @Test
    void reviewConcurrentDisable() throws Exception {
""" + race_setup + """
        var checked = new java.util.concurrent.CountDownLatch(1);
        var resume = new java.util.concurrent.CountDownLatch(1);
        org.mockito.Mockito.doAnswer(call -> {
            Object answer = call.callRealMethod();
            checked.countDown();
            if (!resume.await(15, java.util.concurrent.TimeUnit.SECONDS)) {
                throw new AssertionError("probe timeout");
            }
            return answer;
        }).when(observedGuard).openingBlockReason(org.mockito.Mockito.any(PositionPlan.class));

        try (var pool = java.util.concurrent.Executors.newFixedThreadPool(2)) {
            var pending = pool.submit(() -> execute(ctx.token(), plan.getPublicId().toString(), token));
            assertThat(checked.await(10, java.util.concurrent.TimeUnit.SECONDS)).isTrue();
            var off = pool.submit(() -> {
                disableTaskDefault(ctx.token(), taskPublicId);
                return taskByPublicId(taskPublicId).isEnabled();
            });
            try {
                System.out.println("REVIEW disabled before insert enabled=" +
                    off.get(5, java.util.concurrent.TimeUnit.SECONDS) +
                    " orders=" + ordersOfTask(task.getId()).size());
            } catch (java.util.concurrent.TimeoutException waiting) {
                System.out.println("REVIEW disable waiting for execution");
            } finally {
                resume.countDown();
            }
            int http = pending.get().getResponse().getStatus();
            assertThat(off.get()).isFalse();
            var statuses = ordersOfTask(task.getId()).stream().map(Order::getStatus).toList();
            System.out.println("REVIEW execute HTTP=" + http + " final enabled=" +
                taskByPublicId(taskPublicId).isEnabled() + " orders=" + statuses);
            assertThat(statuses).doesNotContain("NEW");
        }
    }

    @Test
    void reviewRejectedRetry() throws Exception {
""" + reject_setup + """
        jdbcTemplate.update("UPDATE orders SET status='REJECTED', reject_reason='review' WHERE public_id=?", orderPublicId);
        reconciler.reconcileOrders();
        PositionPlan retry = planRepository.findById(plan.getId()).orElseThrow();
        System.out.println("REVIEW rejected order after reconcile=" + retry.getStatus() + " note=" + retry.getExecutionNote());
        String secondToken = precheckToken(ctx.token(), accountPublicId, instrumentId, retry);
        MvcResult result = execute(ctx.token(), plan.getPublicId().toString(), secondToken);
        PositionPlan after = planRepository.findById(plan.getId()).orElseThrow();
        System.out.println("REVIEW rejected order retry HTTP=" + result.getResponse().getStatus()
            + " after=" + after.getStatus() + " note=" + after.getExecutionNote() +
            " orders=" + ordersOfTask(task.getId()).stream().map(Order::getStatus).toList());
    }
"""
with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as temp:
    work = Path(temp)
    shutil.copy("pom.xml", work)
    shutil.copytree(module / "src", work / module / "src")
    shutil.copy(module / "pom.xml", work / module)
    (work / fixture).write_text(source.rstrip()[:-1] + probe + "}\n")
    result = subprocess.run(["mvn", "-o", "-q", "-pl", str(module),
        "-Dtest=TradePlanOpeningGuardApiTest,PositionPlanReconcilerTest,TradeTaskDiagnosisServiceTest",
        "test"], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in result.stdout.splitlines():
        if line.startswith("REVIEW ") or ("ERROR" in line and "token" not in line.lower() and len(line) < 230):
            print(line)
    for report in sorted((work / module / "target/surefire-reports").glob("*.txt")):
        print(report.read_text().splitlines()[3])
    raise SystemExit(result.returncode)

"""Run from repo root. Build a disposable copy of TradeTaskApiTest under this batch."""
from pathlib import Path
import shutil
import subprocess
import tempfile

module = Path("tradepulse-bootstrap")
fixture = module / "src/test/java/com/tradepulse/trade/TradeTaskApiTest.java"
source = fixture.read_text()
start = source.index("        UserContext ctx", source.index("void endToEnd_signalPlanOrderCarryTradeTaskId"))
end = source.index("        // 计划带 trade_task_id", start)
setup = source[start:end].replace('seedCandle(instrumentId, "1d", 100);', '''
        Instant opened = Instant.now().minusSeconds(86400);
        candleRepository.save(new Candle(instrumentId, "BINANCE", "1d", opened,
                BigDecimal.valueOf(100), BigDecimal.valueOf(101), BigDecimal.valueOf(99),
                BigDecimal.valueOf(100), BigDecimal.valueOf(100), "TEST", Instant.now(), Instant.now()));
''').replace("        poller.pollOnce();", '''
        var log = tradeTaskLogRepository.findByTradeTaskIdIn(List.of(task.getId())).stream()
                .filter(l -> l.getEvent().equals("ENABLED")).findFirst().orElseThrow();
        org.springframework.test.util.ReflectionTestUtils.setField(log, "createdAt", opened.plusSeconds(120));
        tradeTaskLogRepository.save(log);
        if (scenario.startsWith("freeze")) {
            request(ctx, "/api/v1/accounts/" + accountPublicId + "/freeze", Map.of("reason", "review"), 200);
        }
        poller.pollOnce();
''')
probe = '''
    @Autowired
    private com.tradepulse.position.service.PositionPlanReconciler reconciler;

    private MvcResult request(UserContext ctx, String path, Object body, int expected) throws Exception {
        MvcResult result = mockMvc.perform(post(path).header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                .contentType(MediaType.APPLICATION_JSON).content(jsonMapper.writeValueAsString(body))).andReturn();
        if (expected > 0) {
            assertThat(result.getResponse().getStatus()).as(path).isEqualTo(expected);
        }
        return result;
    }

    @Test
    void reviewControls() throws Exception {
        for (String scenario : List.of("disabled", "reopened", "freeze-paused", "freeze-resumed", "freeze-auto", "manual-off", "manual-reopened")) {
            reviewOne(scenario);
        }
    }

    private void reviewOne(String scenario) throws Exception {
''' + setup + '''
        var plan = planRepository.findAll().stream().filter(p -> signal.getId().equals(p.getSignalId()))
                .findFirst().orElseThrow();
        System.out.println("REVIEW " + scenario + " initial=" + plan.getStatus() + " note=" + plan.getExecutionNote());
        String route = "/api/v1/position-plans/" + plan.getPublicId();
        if (scenario.startsWith("manual")) {
            request(ctx, route + "/approve", Map.of(), 200);
            request(ctx, "/api/v1/trade-tasks/" + taskPublicId + "/disable", Map.of(), 200);
            if (scenario.equals("manual-reopened")) enableTask(ctx.token(), taskPublicId);
        } else if (scenario.startsWith("freeze")) {
            request(ctx, "/api/v1/accounts/" + accountPublicId + "/unfreeze", Map.of(), 200);
            if (scenario.equals("freeze-resumed")) enableTask(ctx.token(), taskPublicId);
            if (!scenario.equals("freeze-auto")) request(ctx, route + "/approve", Map.of(), 200);
        } else {
            request(ctx, "/api/v1/trade-tasks/" + taskPublicId + "/disable", Map.of(), 200);
            reconciler.reconcileOrders();
            if (scenario.equals("reopened")) enableTask(ctx.token(), taskPublicId);
        }
        var current = taskByPublicId(taskPublicId);
        var saved = planRepository.findById(plan.getId()).orElseThrow();
        var input = jsonMapper.readTree(saved.getInput());
        var computed = jsonMapper.readTree(saved.getComputed());
        var payload = new java.util.HashMap<String,Object>();
        payload.put("instrumentId", instrumentId);
        payload.put("accountPublicId", accountPublicId);
        payload.put("qty", computed.get("qty").asString());
        for (String key : List.of("entry", "side", "stop", "leverage", "period")) {
            if (input.hasNonNull(key)) payload.put(key, input.get(key));
        }
        var precheck = request(ctx, "/api/v1/risk/precheck", payload, 200);
        String token = jsonField(precheck, "orderToken");
        var result = scenario.equals("freeze-auto")
                ? request(ctx, route + "/auto-execute", Map.of(), 0)
                : request(ctx, route + "/execute", Map.of("orderToken", token), 0);
        var orders = orderRepository.findAll().stream()
                .filter(o -> task.getId().equals(o.getTradeTaskId())).map(Order::getStatus).toList();
        System.out.println("REVIEW " + scenario + " enabled=" + current.isEnabled() +
            " pause=" + current.getSuspendedReason() + " before=" + saved.getStatus() +
            " http=" + result.getResponse().getStatus() + " after=" +
            planRepository.findById(plan.getId()).orElseThrow().getStatus() + " orders=" + orders);
    }
'''
probe = probe.replace('"1d"', '"5m"').replace("minusSeconds(86400)", "minusSeconds(300)")
probe = probe.replace('"5000"', '"1000"').replace('"80", "target", "130"', '"93", "target", "121"')
probe = probe.replace("        enableTask(ctx.token(), taskPublicId);\n        TradeTask task", '''
        if (scenario.startsWith("manual")) {
            mockMvc.perform(patch("/api/v1/trade-tasks/" + taskPublicId)
                    .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                    .contentType(MediaType.APPLICATION_JSON)
                    .content(jsonMapper.writeValueAsString(Map.of("executionMode", "MANUAL"))))
                    .andExpect(status().isOk());
        }
        enableTask(ctx.token(), taskPublicId);
        TradeTask task''')
with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as temp:
    work = Path(temp)
    shutil.copy("pom.xml", work)
    shutil.copytree(module / "src", work / module / "src")
    shutil.copy(module / "pom.xml", work / module)
    (work / fixture).write_text(source.rstrip()[:-1] + probe + "}\n")
    result = subprocess.run(["mvn", "-o", "-q", "-pl", str(module),
        "-Dtest=TradeTaskApiTest#reviewControls", "test"], cwd=work, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    for line in result.stdout.splitlines():
        if line.startswith("REVIEW ") or ("ERROR" in line and "token" not in line.lower() and len(line) < 280):
            print(line)
    raise SystemExit(result.returncode)

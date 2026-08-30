package com.tradepulse.agent.service;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import com.tradepulse.agent.service.AgentLlmClient.LlmToolCall;

import tools.jackson.databind.json.JsonMapper;

/** Parse DeepSeek V4 DSML tool markup embedded in assistant content. */
final class DeepseekDsmlSupport {

    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    /** Fullwidth or ASCII pipe variants around DSML. */
    private static final String DSML = "(?:｜|\\|)?DSML(?:｜|\\|)?";

    private static final Pattern THINK =
            Pattern.compile("(?s)<think>(.*?)</think>");
    private static final Pattern TOOL_BLOCK =
            Pattern.compile(
                    "(?s)<" + DSML + "tool_calls>(.*?)</" + DSML + "tool_calls>");
    private static final Pattern INVOKE =
            Pattern.compile(
                    "(?s)<" + DSML + "invoke\\s+name=\"([^\"]+)\">(.*?)</" + DSML + "invoke>");
    private static final Pattern PARAMETER =
            Pattern.compile(
                    "(?s)<"
                            + DSML
                            + "parameter\\s+name=\"([^\"]+)\"(?:\\s+string=\"(true|false)\")?>(.*?)</"
                            + DSML
                            + "parameter>");
    private static final Pattern LOOSE_INVOKE =
            Pattern.compile("(?s)<" + DSML + "invoke\\s+name=\"([^\"]+)\">");

    private DeepseekDsmlSupport() {}

    static ParsedContent parse(String raw) {
        if (raw == null || raw.isBlank()) {
            return new ParsedContent(null, List.of(), null);
        }
        String reasoning = null;
        Matcher think = THINK.matcher(raw);
        if (think.find()) {
            reasoning = think.group(1).trim();
        }
        List<LlmToolCall> calls = parseToolCalls(raw);
        String visible = stripMarkup(raw).trim();
        if (visible.isBlank()) {
            visible = null;
        }
        return new ParsedContent(visible, calls, reasoning);
    }

    static List<LlmToolCall> parseToolCalls(String raw) {
        List<LlmToolCall> calls = new ArrayList<>();
        Matcher block = TOOL_BLOCK.matcher(raw);
        String scope = raw;
        if (block.find()) {
            scope = block.group(1);
        } else if (!LOOSE_INVOKE.matcher(raw).find()) {
            return List.of();
        }
        Matcher invoke = INVOKE.matcher(scope);
        int index = 0;
        boolean matchedClosed = false;
        while (invoke.find()) {
            matchedClosed = true;
            String name = invoke.group(1).trim();
            if (name.isBlank()) {
                continue;
            }
            Map<String, Object> args = parseParameters(invoke.group(2));
            if (args.isEmpty()) {
                args = parseLooseArgs(invoke.group(2));
            }
            String id = "dsml_call_" + (++index) + "_" + UUID.randomUUID().toString().substring(0, 8);
            calls.add(new LlmToolCall(id, name, writeArgs(args)));
        }
        if (!matchedClosed) {
            // Malformed / unclosed invokes: <|DSML|invoke name="x">\npublicId is ...
            Matcher loose = LOOSE_INVOKE.matcher(scope);
            List<int[]> spans = new ArrayList<>();
            List<String> names = new ArrayList<>();
            while (loose.find()) {
                spans.add(new int[] {loose.start(), loose.end()});
                names.add(loose.group(1).trim());
            }
            for (int i = 0; i < spans.size(); i++) {
                int bodyStart = spans.get(i)[1];
                int bodyEnd = i + 1 < spans.size() ? spans.get(i + 1)[0] : scope.length();
                String body = scope.substring(bodyStart, bodyEnd);
                body = body.replaceAll("(?s)</" + DSML + "invoke>.*", "");
                body = body.replaceAll("(?s)</" + DSML + "tool_calls>.*", "");
                Map<String, Object> args = parseParameters(body);
                if (args.isEmpty()) {
                    args = parseLooseArgs(body);
                }
                String name = names.get(i);
                if (name.isBlank()) {
                    continue;
                }
                String id = "dsml_call_" + (++index) + "_" + UUID.randomUUID().toString().substring(0, 8);
                calls.add(new LlmToolCall(id, name, writeArgs(args)));
            }
        }
        return List.copyOf(calls);
    }

    /** Fallback when model writes "publicId is uuid" instead of parameter tags. */
    private static Map<String, Object> parseLooseArgs(String body) {
        Map<String, Object> args = new LinkedHashMap<>();
        if (body == null || body.isBlank()) {
            return args;
        }
        Matcher isForm =
                Pattern.compile("(?m)^\\s*([A-Za-z_][A-Za-z0-9_]*)\\s+is\\s+(.+?)\\s*$").matcher(body);
        while (isForm.find()) {
            args.put(isForm.group(1), isForm.group(2).trim());
        }
        Matcher eqForm =
                Pattern.compile("(?m)^\\s*([A-Za-z_][A-Za-z0-9_]*)\\s*[=:]\\s*(.+?)\\s*$").matcher(body);
        while (eqForm.find()) {
            args.putIfAbsent(eqForm.group(1), eqForm.group(2).trim());
        }
        return args;
    }

    static String stripMarkup(String raw) {
        String out = THINK.matcher(raw).replaceAll("");
        out = TOOL_BLOCK.matcher(out).replaceAll("");
        // orphan invoke blocks
        out = INVOKE.matcher(out).replaceAll("");
        out = out.replaceAll("(?s)<" + DSML + "[^>]*>", "");
        out = out.replaceAll("(?s)</" + DSML + "[^>]*>", "");
        return out.replaceAll("[ \\t]+\\n", "\n").replaceAll("\\n{3,}", "\n\n");
    }

    private static Map<String, Object> parseParameters(String body) {
        Map<String, Object> args = new LinkedHashMap<>();
        Matcher param = PARAMETER.matcher(body == null ? "" : body);
        while (param.find()) {
            String name = param.group(1).trim();
            boolean asString = !"false".equalsIgnoreCase(param.group(2));
            String value = param.group(3) == null ? "" : param.group(3).trim();
            if (asString) {
                args.put(name, value);
            } else {
                args.put(name, parseJsonValue(value));
            }
        }
        return args;
    }

    private static Object parseJsonValue(String raw) {
        try {
            return MAPPER.readValue(raw, Object.class);
        } catch (RuntimeException ex) {
            return raw;
        }
    }

    private static String writeArgs(Map<String, Object> args) {
        try {
            return MAPPER.writeValueAsString(args);
        } catch (RuntimeException ex) {
            return "{}";
        }
    }

    record ParsedContent(String visibleText, List<LlmToolCall> toolCalls, String reasoning) {
        boolean hasToolCalls() {
            return toolCalls != null && !toolCalls.isEmpty();
        }
    }
}

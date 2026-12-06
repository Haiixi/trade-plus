package com.tradepulse.web;

import static org.assertj.core.api.Assertions.assertThat;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

import org.junit.jupiter.api.Test;

/**
 * 双语报错守卫（需求 §15.7 D3 / §15.1 Q3）：中文模式下后端报错也要是中文。前端错误体
 * 优先展示可选字段 messageZh，缺省回退 message——因此每一处
 * {@code new ApiException(} / {@code new ChartApiException(} 的语句（从 new 到语句
 * 结束分号）必须含中日韩字符（message 本身就是中文），或含一个名字里带 zh 的标识符
 * （如 {@code withMessageZh(...)} / 工厂方法的 {@code messageZh} 参数，代表中文透传）。
 *
 * <p>第 1 批已覆盖核心业务包（strategy / subscription / book / backtest / exchange /
 * paper / indicator / auth / watchlist 等），第 2 批补齐 marketdata / chart / agent /
 * alert / position——全部包已覆盖：零整包暂缓、零白名单。失败信息打印违规文件与行号。
 * 纯 JUnit 扫描源码，不起 Spring。
 */
class ExceptionMessageBilingualGuardTest {

    /** 显式白名单：文件相对路径（相对 src/main/java/com/tradepulse）→ 允许未处理的处数。保持为空。 */
    private static final Map<String, Integer> WHITE_LIST = Map.of();

    private static final Pattern NEW_EXCEPTION = Pattern.compile("new (?:Api|ChartApi)Exception\\(");

    /** 中日韩字符：汉字 + 假名 + 谚文 + CJK 标点 + 全角形式。 */
    private static final Pattern CJK = Pattern.compile(
            "[\\u4e00-\\u9fff\\u3040-\\u30ff\\uac00-\\ud7af\\u3000-\\u303f\\uff00-\\uffef]");

    /** 名字里带 zh 的标识符：messageZh / withMessageZh / reasonZh / notFoundMessageZh 等。 */
    private static final Pattern ZH_IDENTIFIER = Pattern.compile("\\w*[Zz][hH]\\w*");

    /** 模块目录 / 仓库根两种 cwd 候选（surefire cwd = 模块目录，见 OrphanConsistencyCheckTest）。 */
    private static Path mainJavaRoot() {
        for (Path candidate : new Path[] {
                Path.of("src", "main", "java", "com", "tradepulse"),
                Path.of("tradepulse-bootstrap", "src", "main", "java", "com", "tradepulse")}) {
            if (Files.isDirectory(candidate)) {
                return candidate;
            }
        }
        throw new IllegalStateException("src/main/java/com/tradepulse not found");
    }

    @Test
    void everyExceptionThrowSiteCarriesChineseMessageOrZhIdentifier() throws IOException {
        Path root = mainJavaRoot();
        // 文件相对路径 → 该文件违规明细（供白名单与失败信息使用）
        Map<String, List<String>> violationsByFile = new LinkedHashMap<>();
        try (Stream<Path> files = Files.walk(root)) {
            List<Path> javaFiles = files
                    .filter(p -> p.toString().endsWith(".java"))
                    .sorted()
                    .toList();
            assertThat(javaFiles).as("必须扫描到主源码文件").isNotEmpty();
            for (Path file : javaFiles) {
                String relative = root.relativize(file).toString().replace('\\', '/');
                String src = Files.readString(file, StandardCharsets.UTF_8);
                List<String> violations = new ArrayList<>();
                Matcher matcher = NEW_EXCEPTION.matcher(src);
                while (matcher.find()) {
                    String statement = statementText(src, matcher.start());
                    if (CJK.matcher(statement).find() || ZH_IDENTIFIER.matcher(statement).find()) {
                        continue;
                    }
                    int line = lineNumberAt(src, matcher.start());
                    violations.add(
                            "com/tradepulse/" + relative + ":" + line + " -> "
                                    + summarize(statement));
                }
                if (!violations.isEmpty()) {
                    violationsByFile.put(relative, violations);
                }
            }
        }

        List<String> failures = new ArrayList<>();
        for (Map.Entry<String, List<String>> entry : violationsByFile.entrySet()) {
            int allowed = WHITE_LIST.getOrDefault(entry.getKey(), 0);
            if (entry.getValue().size() > allowed) {
                entry.getValue().forEach(item -> failures.add(item));
            }
        }
        assertThat(failures)
                .as("以下 ApiException/ChartApiException 抛出点既无中文消息也无 zh 标识符"
                        + "（全部包必须覆盖：零暂缓、零白名单）")
                .isEmpty();
    }

    // ------------------------------------------------------------------
    // 语句截取：从 new 开始，字符串感知地跟踪括号深度；构造器闭括号后继续
    // 消费链式调用（.withMessageZh(...)），直到深度 0 遇到分号。

    private static String statementText(String src, int start) {
        int i = indexOfOpenParen(src, start);
        int depth = 0;
        boolean inString = false;
        boolean closed = false;
        while (i < src.length()) {
            char c = src.charAt(i);
            if (inString) {
                if (c == '\\') {
                    i += 2;
                    continue;
                }
                if (c == '"') {
                    inString = false;
                }
            } else if (c == '"') {
                inString = true;
            } else if (c == '(') {
                depth++;
            } else if (c == ')') {
                depth--;
                if (depth == 0) {
                    closed = true;
                }
            } else if (c == ';' && (closed || depth == 0)) {
                return src.substring(start, i + 1);
            }
            i++;
        }
        return src.substring(start, Math.min(src.length(), start + 400));
    }

    private static int indexOfOpenParen(String src, int from) {
        boolean inString = false;
        for (int i = from; i < src.length(); i++) {
            char c = src.charAt(i);
            if (inString) {
                if (c == '\\') {
                    i++;
                    continue;
                }
                if (c == '"') {
                    inString = false;
                }
            } else if (c == '"') {
                inString = true;
            } else if (c == '(') {
                return i;
            }
        }
        return src.length();
    }

    private static int lineNumberAt(String src, int position) {
        int line = 1;
        for (int i = 0; i < position && i < src.length(); i++) {
            if (src.charAt(i) == '\n') {
                line++;
            }
        }
        return line;
    }

    private static String summarize(String statement) {
        String flat = statement.replaceAll("\\s+", " ");
        return flat.length() <= 120 ? flat : flat.substring(0, 120) + "…";
    }
}

package com.tradepulse.marketdata.adapter;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;

import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

@Component
public class CsvImportAdapter {

    public ParsedCsv parse(InputStream inputStream, String fileLabel, List<String> requiredHeaders) {
        try (BufferedReader reader =
                new BufferedReader(new InputStreamReader(inputStream, StandardCharsets.UTF_8))) {
            String headerLine = reader.readLine();
            if (headerLine == null || headerLine.isBlank()) {
                throw validation(fileLabel, 1, "missing header row", "缺少表头行");
            }
            // Strip UTF-8 BOM if present
            if (!headerLine.isEmpty() && headerLine.charAt(0) == '\uFEFF') {
                headerLine = headerLine.substring(1);
            }

            List<String> headers = parseLine(headerLine);
            Map<String, Integer> indexByHeader = new HashMap<>();
            for (int i = 0; i < headers.size(); i++) {
                indexByHeader.put(headers.get(i).trim(), i);
            }
            for (String required : requiredHeaders) {
                if (!indexByHeader.containsKey(required)) {
                    throw validation(fileLabel, 1, "missing required column: " + required, "缺少必需列：" + required);
                }
            }

            List<CsvRow> rows = new ArrayList<>();
            int lineNumber = 1;
            String line;
            while ((line = reader.readLine()) != null) {
                lineNumber++;
                if (line.isBlank()) {
                    continue;
                }
                List<String> values = parseLine(line);
                rows.add(new CsvRow(lineNumber, values, indexByHeader));
            }
            return new ParsedCsv(fileLabel, rows);
        } catch (ApiException ex) {
            throw ex;
        } catch (IOException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    fileLabel + ": failed to read CSV (" + ex.getMessage() + ")")
                    .withMessageZh(fileLabel + "：CSV 读取失败（" + ex.getMessage() + "）");
        }
    }

    static List<String> parseLine(String line) {
        List<String> fields = new ArrayList<>();
        StringBuilder current = new StringBuilder();
        boolean inQuotes = false;
        for (int i = 0; i < line.length(); i++) {
            char c = line.charAt(i);
            if (inQuotes) {
                if (c == '"') {
                    if (i + 1 < line.length() && line.charAt(i + 1) == '"') {
                        current.append('"');
                        i++;
                    } else {
                        inQuotes = false;
                    }
                } else {
                    current.append(c);
                }
            } else if (c == '"') {
                inQuotes = true;
            } else if (c == ',') {
                fields.add(current.toString());
                current.setLength(0);
            } else {
                current.append(c);
            }
        }
        fields.add(current.toString());
        return fields;
    }

    private static ApiException validation(
            String fileLabel, int lineNumber, String reason, String reasonZh) {
        return new ApiException(
                ErrorCode.VALIDATION_ERROR,
                HttpStatus.BAD_REQUEST,
                fileLabel + " line " + lineNumber + ": " + reason)
                .withMessageZh(fileLabel + " 第 " + lineNumber + " 行：" + reasonZh);
    }

    public record ParsedCsv(String fileLabel, List<CsvRow> rows) {}

    public static final class CsvRow {
        private final int lineNumber;
        private final List<String> values;
        private final Map<String, Integer> indexByHeader;

        CsvRow(int lineNumber, List<String> values, Map<String, Integer> indexByHeader) {
            this.lineNumber = lineNumber;
            this.values = values;
            this.indexByHeader = indexByHeader;
        }

        public int lineNumber() {
            return lineNumber;
        }

        public String get(String column) {
            Integer idx = indexByHeader.get(column);
            if (idx == null || idx >= values.size()) {
                return "";
            }
            return values.get(idx).trim();
        }

        public String require(String column, String fileLabel) {
            String value = get(column);
            if (value == null || value.isBlank()) {
                throw validation(fileLabel, lineNumber, "missing required value: " + column, "缺少必需值：" + column);
            }
            return value;
        }
    }
}

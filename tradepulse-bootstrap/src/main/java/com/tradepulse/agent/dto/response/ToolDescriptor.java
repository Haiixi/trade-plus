package com.tradepulse.agent.dto.response;

import java.util.List;
import java.util.Map;

public record ToolDescriptor(
        String name, String description, Map<String, Object> properties, List<String> required) {

    public ToolDescriptor(String name, String description) {
        this(name, description, Map.of(), List.of());
    }

    public ToolDescriptor {
        properties = properties == null ? Map.of() : Map.copyOf(properties);
        required = required == null ? List.of() : List.copyOf(required);
    }
}

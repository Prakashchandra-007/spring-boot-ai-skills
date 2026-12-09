package com.edge.orders.support;

import java.util.HashMap;
import java.util.Map;

public class Outer {
    private final Map<String, Integer> counts = new HashMap<>() {{
        put("a", 1);
    }};

    public int count(String key) {
        return new Inner().lookup(key);
    }

    class Inner {
        int lookup(String key) {
            return helper(key);
        }
    }

    private int helper(String key) {
        return counts.getOrDefault(key, 0);
    }

    static class Builder {
        Outer build() {
            return new Outer();
        }
    }
}

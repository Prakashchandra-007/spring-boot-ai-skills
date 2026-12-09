package com.edge.billing;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/** Endpoint paths written in the less common ways: named path, placeholder, constant. */
@RestController
@RequestMapping(path = "${billing.prefix:/billing}", produces = "application/json")
public class StatusController {

    @GetMapping(BillingPaths.HEALTH)
    public String health() {
        return "UP";
    }

    @GetMapping(value = {"/version", "/v"})
    public String version() {
        return "1";
    }

    @GetMapping(path = UNKNOWN_PATH)
    public String unresolved() {
        return "?";
    }
}

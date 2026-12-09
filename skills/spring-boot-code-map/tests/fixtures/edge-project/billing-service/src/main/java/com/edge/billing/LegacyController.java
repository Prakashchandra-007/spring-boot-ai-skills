package com.edge.billing;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping(produces = "text/plain")
public class LegacyController {

    @GetMapping("/legacy")
    public String legacy() {
        return "old";
    }
}

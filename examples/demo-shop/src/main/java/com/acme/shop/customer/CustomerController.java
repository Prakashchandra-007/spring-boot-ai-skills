package com.acme.shop.customer;
@RestController
@RequestMapping("/api/customers")
@RequiredArgsConstructor
public class CustomerController {
    private final CustomerService customerService;
    @PostMapping public Customer signup(@RequestBody SignupRequest req) { return customerService.register(req); }
    
}

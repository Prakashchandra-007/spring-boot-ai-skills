package com.acme.shop.customer;
@Service
@RequiredArgsConstructor
public class CustomerService {
    private final CustomerRepository customerRepository;
    public Customer getCustomer(Long id) { return customerRepository.findById(id).orElseThrow(() -> new CustomerNotFoundException(id)); }
    public Customer register(SignupRequest req) {
        if (customerRepository.existsByEmail(req.getEmail())) throw new IllegalStateException("Email already used");
        return customerRepository.save(new Customer(req.getName(), req.getEmail()));
    }
}

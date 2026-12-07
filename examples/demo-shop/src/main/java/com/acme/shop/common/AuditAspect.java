package com.acme.shop.common;
@Aspect
@Component
@Slf4j
public class AuditAspect {
    @Pointcut("execution(public * com.acme.shop..*Controller.*(..))")
    public void apiCalls() {}

    /** Writes an audit line for every function marked @Audited, with who did it and how long it took. */
    @Around("@annotation(audited)")
    public Object audit(ProceedingJoinPoint pjp, Audited audited) throws Throwable {
        long start = System.currentTimeMillis();
        try {
            return pjp.proceed();
        } finally {
            log.info("AUDIT {} by {} took {} ms", audited.action(), currentUser(), System.currentTimeMillis() - start);
        }
    }

    @Before("apiCalls()")
    public void logRequest(JoinPoint jp) {
        log.debug("API call {}", jp.getSignature());
    }

    private String currentUser() { return SecurityContextHolder.getContext().getAuthentication().getName(); }
}

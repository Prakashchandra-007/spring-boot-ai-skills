package com.edge.orders.aop;

import org.aspectj.lang.ProceedingJoinPoint;
import org.aspectj.lang.annotation.Around;
import org.aspectj.lang.annotation.Aspect;
import org.aspectj.lang.annotation.Before;
import org.aspectj.lang.annotation.Pointcut;
import org.springframework.stereotype.Component;

@Aspect
@Component
public class TimingAspect {

    @Pointcut("execution(public * com.edge.orders.service..*Service.*(..))")
    public void serviceMethods() {
    }

    @Around("serviceMethods() && !within(com.edge.orders.service.PricingService)")
    public Object time(ProceedingJoinPoint pjp) throws Throwable {
        return pjp.proceed();
    }

    @Before("@annotation(tracked)")
    public void track(Tracked tracked) {
    }

    @Before("bean(*Publisher) || within(com.edge.orders.jobs..*)")
    public void beforeInfra() {
    }
}

package com.edge.orders.jobs;

import com.edge.orders.repository.OrderRepository;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
public class CleanupJob {
    private final OrderRepository repo;

    public CleanupJob(OrderRepository repo) {
        this.repo = repo;
    }

    @Scheduled(cron = "${app.cleanup.cron}")
    public void purgeOld() {
        repo.deleteAll();
    }

    @Scheduled(fixedDelay = 5000)
    public void heartbeat() {
    }
}

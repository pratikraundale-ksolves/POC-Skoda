// [POC] Prometheus metrics for the reservation backend (prom-client).
// Exposed at GET /metrics and scraped by Prometheus through a ServiceMonitor.
import client from "prom-client";
import mongoose from "mongoose";

export const register = new client.Registry();

// Node.js process metrics: CPU, memory, heap, event-loop lag, GC, handles.
client.collectDefaultMetrics({ register });

// RED metrics for every HTTP request.
const httpRequestDuration = new client.Histogram({
  name: "http_request_duration_seconds",
  help: "Duration of HTTP requests in seconds",
  labelNames: ["method", "route", "status_code"],
  buckets: [0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10],
  registers: [register],
});

// Business metrics.
export const reservationsCreated = new client.Counter({
  name: "reservations_created_total",
  help: "Reservations saved to the database",
  registers: [register],
});
export const reservationsRejected = new client.Counter({
  name: "reservations_rejected_total",
  help: "Reservations rejected because the form was incomplete or invalid",
  registers: [register],
});

// Database connection state, read at every scrape.
new client.Gauge({
  name: "mongodb_connection_up",
  help: "1 when the app is connected to MongoDB, else 0",
  registers: [register],
  collect() {
    this.set(mongoose.connection.readyState === 1 ? 1 : 0);
  },
});

// Known routes keep the `route` label small; anything else is "other".
const KNOWN_ROUTES = new Set(["/", "/api/v1/reservation/send"]);
const SKIP = new Set(["/metrics", "/healthz"]);

export const metricsMiddleware = (req, res, next) => {
  if (SKIP.has(req.path)) return next();
  const end = httpRequestDuration.startTimer();
  res.on("finish", () => {
    const path = req.originalUrl.split("?")[0];
    end({
      method: req.method,
      route: KNOWN_ROUTES.has(path) ? path : "other",
      status_code: String(res.statusCode),
    });
  });
  next();
};

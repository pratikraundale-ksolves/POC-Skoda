// Original: FullStack-Application backend/app.js (commit 3cc093e).
// [POC] changes are marked; everything else is unchanged.
import express from "express";
import dotenv from "dotenv";
import cors from "cors";
import { errorMiddleware } from "./middlewares/error.js";
import reservationRouter from "./routes/reservationRoute.js";
import { dbConnection } from "./database/dbConnection.js";
import { register, metricsMiddleware } from "./metrics.js"; // [POC]

const app = express();
dotenv.config({ path: "./config.env" });

app.use(metricsMiddleware); // [POC] time every request (must be first)

app.use(
  cors({
    origin: [process.env.FRONTEND_URL],
    methods: ["POST"],
    credentials: true,
  })
);
app.use(express.json());
app.use(express.urlencoded({ extended: true }));

app.use("/api/v1/reservation", reservationRouter);
app.get("/", (req, res, next)=>{return res.status(200).json({
  success: true,
  message: "HELLO WORLD AGAIN"
})})

// [POC] Prometheus scrape endpoint
app.get("/metrics", async (req, res) => {
  res.set("Content-Type", register.contentType);
  res.end(await register.metrics());
});

// [POC] Kubernetes liveness/readiness probe: the process is serving.
// Database health is reported separately (mongodb_connection_up metric), so a
// database outage shows up as errors on the dashboard instead of pods vanishing.
app.get("/healthz", (req, res) => res.status(200).json({ status: "ok" }));

dbConnection();

app.use(errorMiddleware);

export default app;

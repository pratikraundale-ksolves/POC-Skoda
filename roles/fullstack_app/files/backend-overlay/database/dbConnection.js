// Original: FullStack-Application backend/database/dbConnection.js (commit 3cc093e).
// [POC] retry the first connection. Mongoose does not retry an initial connect
// that fails, so if MongoDB started after the app, the app never connected.
import mongoose from "mongoose";

export const dbConnection = () => {
  mongoose
    .connect(process.env.MONGO_URI, {
      dbName: "RESERVATIONS",
    })
    .then(() => {
      console.log("Connected to database!");
    })
    .catch((err) => {
      console.log(`Some error occured while connecing to database: ${err}`);
      setTimeout(dbConnection, 5000); // [POC] try again in 5 s
    });
};

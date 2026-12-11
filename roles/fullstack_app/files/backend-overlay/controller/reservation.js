// Original: FullStack-Application backend/controller/reservation.js (commit 3cc093e).
// [POC] changes: count created / rejected reservations for the dashboard.
import ErrorHandler from "../middlewares/error.js";
import { Reservation } from "../models/reservation.js";
import { reservationsCreated, reservationsRejected } from "../metrics.js"; // [POC]


const send_reservation = async (req, res, next) => {
  const { firstName, lastName, email, date, time, phone } = req.body;
  if (!firstName || !lastName || !email || !date || !time || !phone) {
    reservationsRejected.inc(); // [POC]
    return next(new ErrorHandler("Please Fill Full Reservation Form!", 400));
  }

  try {
    await Reservation.create({ firstName, lastName, email, date, time, phone });
    reservationsCreated.inc(); // [POC]
    res.status(201).json({
      success: true,
      message: "Reservation Sent Successfully!",
    });
  } catch (error) {
    // Handle Mongoose validation errors
    if (error.name === 'ValidationError') {
      reservationsRejected.inc(); // [POC]
      const validationErrors = Object.values(error.errors).map(err => err.message);
      return next(new ErrorHandler(validationErrors.join(', '), 400));
    }

    // Handle other errors
    return next(error);
  }
};


export default send_reservation;

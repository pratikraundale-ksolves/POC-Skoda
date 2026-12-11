// Original: FullStack-Application backend/middlewares/error.js (commit 3cc093e).
// [POC] bug fix: the ValidationError branch used an undefined `error` variable
// (crashing the request with a 500) and called next() from inside the error
// handler. It now answers 400 with the validation messages.
class ErrorHandler extends Error {
  constructor(message, statusCode) {
    super(message);
    this.statusCode = statusCode;
  }
}

export const errorMiddleware = (err, req, res, next) => {
  err.message = err.message || "Internal Server Error";
  err.statusCode = err.statusCode || 500;

  if (err.name === "CastError") {
    const message = `Resource not found. Invalid: ${err.path}`;
    err = new ErrorHandler(message, 400);
  }


  if (err.name === 'ValidationError') {
    const validationErrors = Object.values(err.errors).map(e => e.message); // [POC] was error.errors
    err = new ErrorHandler(validationErrors.join(', '), 400);               // [POC] was return next(...)
  }


  return res.status(err.statusCode).json({
    success: false,
    message: err.message,
  });
};

export default ErrorHandler;

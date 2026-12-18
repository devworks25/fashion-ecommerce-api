"""Domain exceptions and the FastAPI handlers that turn them into JSON errors."""

import logging

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class StoreError(Exception):
    """Base class for every expected error raised by the store.

    Attributes:
        message: Human readable error message.
        status_code: HTTP status code to return.
        error_code: Short machine friendly error code.
        details: Optional extra data for the client.
    """

    status_code = 400
    error_code = "store_error"

    def __init__(self, message: str, details: dict | None = None):
        """Create the error.

        Args:
            message: Human readable error message.
            details: Optional extra data for the client.
        """
        super().__init__(message)
        self.message = message
        self.details = details or {}


class BadRequestError(StoreError):
    """Raised when the request data is not valid for the operation."""

    status_code = 400
    error_code = "bad_request"


class AuthenticationError(StoreError):
    """Raised when a token is missing, expired or invalid."""

    status_code = 401
    error_code = "unauthorized"


class PermissionDeniedError(StoreError):
    """Raised when the caller is logged in but not allowed to do the action."""

    status_code = 403
    error_code = "forbidden"


class InsufficientScopeError(PermissionDeniedError):
    """Raised when the token is valid but does not carry a required scope."""

    error_code = "insufficient_scope"

    def __init__(self, required_scope: str):
        """Create the error.

        Args:
            required_scope: The scope the token must have.
        """
        super().__init__(
            f"Your token does not have the '{required_scope}' scope. Log in again asking for this scope.",
            details={"required_scope": required_scope},
        )
        self.required_scope = required_scope


class NotFoundError(StoreError):
    """Raised when a requested record does not exist."""

    status_code = 404
    error_code = "not_found"


class ConflictError(StoreError):
    """Raised when a record already exists or is in the wrong state."""

    status_code = 409
    error_code = "conflict"


class OutOfStockError(StoreError):
    """Raised when there is not enough stock to complete the request."""

    status_code = 409
    error_code = "out_of_stock"


def build_error_body(error_code: str, message: str, details: dict | None = None) -> dict:
    """Build the standard JSON error body.

    Args:
        error_code: Short machine friendly error code.
        message: Human readable message.
        details: Optional extra data.

    Returns:
        dict: The error body sent to the client.
    """
    return {"error": {"code": error_code, "message": message, "details": details or {}}}


async def handle_store_error(request: Request, error: StoreError) -> JSONResponse:
    """Convert a StoreError into a JSON response.

    Args:
        request: The incoming request.
        error: The raised store error.

    Returns:
        JSONResponse: Error response with the matching status code.
    """
    headers = None
    if isinstance(error, AuthenticationError):
        headers = {"WWW-Authenticate": "Bearer"}
    if isinstance(error, InsufficientScopeError):
        headers = {"WWW-Authenticate": f'Bearer error="insufficient_scope", scope="{error.required_scope}"'}
    return JSONResponse(
        status_code=error.status_code,
        content=build_error_body(error.error_code, error.message, error.details),
        headers=headers,
    )


async def handle_aws_error(request: Request, error: Exception) -> JSONResponse:
    """Convert an unexpected AWS error into a safe 503 response.

    Args:
        request: The incoming request.
        error: The boto3 or botocore error.

    Returns:
        JSONResponse: A 503 response without internal details.
    """
    logger.exception("DynamoDB error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=503,
        content=build_error_body("database_unavailable", "The store database is not available right now."),
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach all custom exception handlers to the FastAPI app.

    Args:
        app: The FastAPI application.
    """
    app.add_exception_handler(StoreError, handle_store_error)
    app.add_exception_handler(ClientError, handle_aws_error)
    app.add_exception_handler(BotoCoreError, handle_aws_error)

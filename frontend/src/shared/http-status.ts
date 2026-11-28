/**
 * The HTTP statuses the pages and their tests name, by the names Python's
 * http.HTTPStatus gives them, as the backend does (inventory-tng-88ff).
 * Only those used: add one when a page or test needs it.
 */
export const HTTP_STATUS = {
  OK: 200,
  CREATED: 201,
  NO_CONTENT: 204,
  BAD_REQUEST: 400,
  FORBIDDEN: 403,
  CONFLICT: 409,
  IM_A_TEAPOT: 418,
  UNPROCESSABLE_CONTENT: 422,
  TOO_MANY_REQUESTS: 429,
  INTERNAL_SERVER_ERROR: 500,
  BAD_GATEWAY: 502,
  SERVICE_UNAVAILABLE: 503,
  GATEWAY_TIMEOUT: 504,
} as const;

/**
 * The HTTP statuses the pages and their tests name, by the names Python's
 * http.HTTPStatus gives them, in camelCase (inventory-tng-88ff).
 * Only those used: add one when a page or test needs it.
 */
export const HTTP_STATUS = {
  ok: 200,
  created: 201,
  noContent: 204,
  badRequest: 400,
  forbidden: 403,
  conflict: 409,
  // biome-ignore lint/style/useNamingConvention: Python's HTTPStatus.IM_A_TEAPOT in camelCase, its one-letter word a capital
  imATeapot: 418,
  unprocessableContent: 422,
  tooManyRequests: 429,
  internalServerError: 500,
  badGateway: 502,
  serviceUnavailable: 503,
  gatewayTimeout: 504,
} as const;

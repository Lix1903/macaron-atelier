export class ApiOrderOutcomeUnknownError extends Error {
  constructor() {
    super("The order response could not be read after the server accepted the request");
    this.name = "ApiOrderOutcomeUnknownError";
  }
}

export function isOrderOutcomeUnknown(error) {
  if (error instanceof TypeError) return true;
  if (!(error instanceof Error)) return false;

  if (error.name === "ApiTimeoutError" || error.name === "ApiOrderOutcomeUnknownError") {
    return true;
  }

  return typeof error.status === "number" && (error.status === 408 || error.status >= 500);
}

export async function parseOrderResponse(response, readJson) {
  try {
    return await readJson(response);
  } catch (error) {
    if (response.ok) throw new ApiOrderOutcomeUnknownError();
    throw error;
  }
}

export class ApiOrderOutcomeUnknownError extends Error {}

export function isOrderOutcomeUnknown(error: unknown): boolean;

export function parseOrderResponse<T>(
  response: Response,
  readJson: (response: Response) => Promise<T>,
): Promise<T>;

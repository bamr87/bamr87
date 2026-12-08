// The chat's notifications, in one voice: a failure says what failed and why, and stays long enough to read.
import { notifications } from '@mantine/notifications';

/** An error in words: an Error's message, a server error object's `message`, else the value as JSON. */
export function errorText(e: unknown): string {
  if (e instanceof Error) return e.message;
  if (typeof e === 'string') return e;
  if (typeof e === 'object' && e !== null && 'message' in e && typeof e.message === 'string') return e.message;
  return JSON.stringify(e) ?? String(e);
}

/** A rejected promise's handler: `promise.catch(failed('Could not send'))`. */
export const failed = (title: string) => (e: unknown): void => {
  notifications.show({ color: 'red', title, message: errorText(e), autoClose: 10_000 });
};

export function done(message: string, title?: string): void {
  notifications.show({ color: 'teal', title, message, autoClose: 4000 });
}

export function warn(message: string, title?: string): void {
  notifications.show({ color: 'yellow', title, message, autoClose: 8000 });
}

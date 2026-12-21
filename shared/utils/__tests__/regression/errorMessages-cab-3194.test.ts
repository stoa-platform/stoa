import { describe, it, expect } from 'vitest';
import { getFriendlyError, getFriendlyErrorMessage } from '../../errorMessages';

describe('regression/CAB-3194', () => {
  describe.each([{ message: 42 }, { message: { reason: 'failed' } }, { message: ['failed'] }])(
    'with message $message',
    ({ message }) => {
      it('returns the custom fallback', () => {
        expect(getFriendlyError({ message }, 'Recommencer')).toEqual({
          message: 'Recommencer',
          action: 'retry',
        });
      });

      it('returns the generic error without a fallback', () => {
        expect(getFriendlyError({ message })).toEqual({
          message: 'Something went wrong. Please try again later.',
          action: 'retry',
        });
      });

      it('prioritizes the HTTP status over the fallback', () => {
        const error = { message, response: { status: 401 } };
        expect(getFriendlyError(error, 'Recommencer')).toEqual({
          message: 'Your session has expired. Please log in again.',
          action: 'login',
        });
      });

      it('prioritizes network errors over the fallback', () => {
        const error = { message, code: 'ERR_NETWORK' };
        expect(getFriendlyError(error, 'Recommencer')).toEqual({
          message: 'Unable to connect to the server. Please check your connection.',
          action: 'retry',
        });
      });
    }
  );
});

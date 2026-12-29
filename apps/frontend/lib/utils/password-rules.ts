export interface PasswordEvaluation {
  hasMinLength: boolean;
  hasUppercase: boolean;
  hasLowercase: boolean;
  hasDigit: boolean;
  hasSymbol: boolean;
  isDifferentFromCurrent: boolean;
  score: number;
  isValid: boolean;
}

export function evaluatePassword(password: string, currentPassword?: string): PasswordEvaluation {
  const hasMinLength = password.length >= 12;
  const hasUppercase = /[A-Z]/.test(password);
  const hasLowercase = /[a-z]/.test(password);
  const hasDigit = /[0-9]/.test(password);
  const hasSymbol = /[^A-Za-z0-9]/.test(password);
  const isDifferentFromCurrent = !currentPassword || password !== currentPassword;

  let score = 0;
  if (hasMinLength) score++;
  if (hasUppercase && hasLowercase) score++;
  if (hasDigit) score++;
  if (hasSymbol) score++;

  const isValid =
    hasMinLength &&
    hasUppercase &&
    hasLowercase &&
    hasDigit &&
    hasSymbol &&
    isDifferentFromCurrent;

  return {
    hasMinLength,
    hasUppercase,
    hasLowercase,
    hasDigit,
    hasSymbol,
    isDifferentFromCurrent,
    score,
    isValid,
  };
}

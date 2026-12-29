import { describe, expect, it } from 'vitest';
import { evaluatePassword } from '@/lib/utils/password-rules';

describe('evaluatePassword', () => {
  it('detects missing length, uppercase, lowercase, digit, and symbol', () => {
    const res = evaluatePassword('short');
    expect(res.hasMinLength).toBe(false);
    expect(res.hasUppercase).toBe(false);
    expect(res.hasLowercase).toBe(true);
    expect(res.hasDigit).toBe(false);
    expect(res.hasSymbol).toBe(false);
    expect(res.isValid).toBe(false);
    expect(res.score).toBe(0);
  });

  it('detects when new password equals current password', () => {
    const res = evaluatePassword('ValidPass123!@#', 'ValidPass123!@#');
    expect(res.hasMinLength).toBe(true);
    expect(res.hasUppercase).toBe(true);
    expect(res.hasLowercase).toBe(true);
    expect(res.hasDigit).toBe(true);
    expect(res.hasSymbol).toBe(true);
    expect(res.isDifferentFromCurrent).toBe(false);
    expect(res.isValid).toBe(false);
  });

  it('validates compliant password different from current', () => {
    const res = evaluatePassword('ValidPass123!@#', 'OldPass123!@#');
    expect(res.hasMinLength).toBe(true);
    expect(res.isDifferentFromCurrent).toBe(true);
    expect(res.score).toBe(4);
    expect(res.isValid).toBe(true);
  });
});

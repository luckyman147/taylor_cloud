import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { PasswordStrengthIndicator } from '@/components/settings/security/password-strength-indicator';
import { evaluatePassword } from '@/lib/utils/password-rules';

describe('PasswordStrengthIndicator', () => {
  it('renders check indicators for password evaluation', () => {
    const evaluation = evaluatePassword('Password123!', 'OldPass123!');
    render(<PasswordStrengthIndicator evaluation={evaluation} />);

    expect(screen.getByText(/12\+ characters/i)).toBeInTheDocument();
    expect(screen.getByText(/uppercase & lowercase/i)).toBeInTheDocument();
    expect(screen.getByText(/number/i)).toBeInTheDocument();
    expect(screen.getByText(/symbol/i)).toBeInTheDocument();
  });
});

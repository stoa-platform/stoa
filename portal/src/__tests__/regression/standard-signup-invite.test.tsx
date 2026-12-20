// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { SignupPage } from '../../pages/signup/SignupPage';
import type { SignupRequest } from '../../services/signup';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

describe('regression/CAB-3159', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it('requires an invitation for standard signup', async () => {
    const user = userEvent.setup();
    const requests: SignupRequest[] = [];
    server.use(
      http.post('*/v1/self-service/tenants', async ({ request }) => {
        const body = (await request.json()) as SignupRequest;
        requests.push(body);
        return HttpResponse.json({
          tenant_id: body.name,
          status: 'provisioning',
          plan: body.plan,
          poll_url: `/v1/self-service/tenants/${body.name}/status`,
        });
      })
    );

    const { unmount } = renderWithProviders(<SignupPage />);
    const submit = screen.getByRole('button', { name: 'Create Organization' });
    const form = submit.closest('form');
    if (!form) {
      throw new Error('Expected signup submit button to be inside a form');
    }

    await user.type(screen.getByLabelText('Organization name'), 'Acme Corp');
    await user.type(screen.getByLabelText('Email'), 'user@example.com');
    await user.click(screen.getByLabelText('Standard plan'));

    const inviteInput = screen.getByLabelText('Invite code');
    expect(inviteInput).toBeRequired();
    expect(screen.getByText('Invite code *')).toBeInTheDocument();
    expect(submit).toBeDisabled();

    // Empty code is blocked even on direct form submission.
    fireEvent.submit(form);
    expect(requests).toHaveLength(0);

    // Whitespace-only code is also blocked with no network call.
    await user.type(inviteInput, '   ');
    expect(submit).toBeDisabled();
    fireEvent.submit(form);
    expect(requests).toHaveLength(0);

    // Non-empty code allows submission and sends the trimmed value.
    await user.clear(inviteInput);
    await user.type(inviteInput, '  BETA2026  ');
    expect(submit).toBeEnabled();
    await user.click(submit);

    expect(await screen.findByText('Welcome to STOA!')).toBeInTheDocument();
    expect(requests).toEqual([
      {
        name: 'acme-corp',
        display_name: 'Acme Corp',
        owner_email: 'user@example.com',
        plan: 'standard',
        invite_code: 'BETA2026',
      },
    ]);

    // Trial signup remains optional and succeeds without an invitation code.
    unmount();
    renderWithProviders(<SignupPage />);

    const trialInvite = screen.getByLabelText('Invite code');
    expect(trialInvite).not.toBeRequired();
    expect(screen.getByText('Invite code')).toBeInTheDocument();

    await user.type(screen.getByLabelText('Organization name'), 'Trial Org');
    await user.type(screen.getByLabelText('Email'), 'trial@example.com');

    const trialSubmit = screen.getByRole('button', { name: 'Create Organization' });
    expect(trialSubmit).toBeEnabled();
    await user.click(trialSubmit);

    expect(await screen.findByText('Welcome to STOA!')).toBeInTheDocument();
    expect(requests).toHaveLength(2);
    expect(requests[1]).toEqual({
      name: 'trial-org',
      display_name: 'Trial Org',
      owner_email: 'trial@example.com',
      plan: 'trial',
    });
  });
});

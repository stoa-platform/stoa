// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderWithProviders } from '../../test/helpers';
import type { ProtocolBinding } from '../../types';
import { UACTooltip } from './UACTooltip';

const restBinding: ProtocolBinding = {
  protocol: 'rest',
  enabled: true,
  endpoint: '/api/v1/weather',
};

const bindingCases: { label: string; binding: ProtocolBinding; detail: string }[] = [
  { label: 'REST', binding: restBinding, detail: '/api/v1/weather' },
  {
    label: 'MCP',
    binding: {
      protocol: 'mcp',
      enabled: true,
      tool_name: 'get_weather',
      operations: ['weather'],
      endpoint: '/mcp/weather',
    },
    detail: 'tool: get_weather',
  },
  {
    label: 'GraphQL',
    binding: {
      protocol: 'graphql',
      enabled: true,
      operations: ['currentWeather', 'forecast'],
      endpoint: '/graphql',
    },
    detail: 'currentWeather, forecast',
  },
  {
    label: 'gRPC',
    binding: { protocol: 'grpc', enabled: true, operations: [], endpoint: 'Weather/GetForecast' },
    detail: 'Weather/GetForecast',
  },
  { label: 'Kafka', binding: { protocol: 'kafka', enabled: true }, detail: 'Enabled' },
];

describe('UACTooltip', () => {
  it('displays the contract heading and tagline', () => {
    renderWithProviders(<UACTooltip contractName="Weather Contract" bindings={[]} />);

    expect(screen.getByText('Universal API Contract')).toBeVisible();
    expect(screen.getByText('One contract, zero duplication.')).toBeVisible();
  });

  it('lists only enabled bindings', () => {
    const bindings: ProtocolBinding[] = [
      restBinding,
      { protocol: 'graphql', enabled: false, endpoint: '/graphql' },
      { protocol: 'kafka', enabled: true },
    ];
    renderWithProviders(<UACTooltip contractName="Weather Contract" bindings={bindings} />);

    expect(screen.getByText('REST')).toBeVisible();
    expect(screen.getByText('Kafka')).toBeVisible();
    expect(screen.queryByText('GraphQL')).not.toBeInTheDocument();
    expect(screen.queryByText('/graphql')).not.toBeInTheDocument();
  });

  it.each(bindingCases)(
    'displays the $label label and $detail detail',
    ({ label, binding, detail }) => {
      renderWithProviders(<UACTooltip contractName="Weather Contract" bindings={[binding]} />);

      expect(screen.getByText(label)).toBeVisible();
      expect(screen.getByText(detail)).toBeVisible();
    }
  );

  it.each([
    { destination: 'default', props: {}, href: '/docs/uac' },
    { destination: 'custom', props: { docsUrl: '/custom-docs' }, href: '/custom-docs' },
  ])('links to the $destination documentation in a new tab', ({ props, href }) => {
    renderWithProviders(<UACTooltip contractName="Weather Contract" bindings={[]} {...props} />);

    const link = screen.getByRole('link', { name: 'Learn more' });
    expect(link).toHaveAttribute('href', href);
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  });
});

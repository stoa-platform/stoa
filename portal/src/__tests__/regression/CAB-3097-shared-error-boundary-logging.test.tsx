// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ErrorBoundary } from '@stoa/shared/components/ErrorBoundary';

function SyntheticRenderFailure({ error }: { error?: Error }) {
  if (error) {
    throw error;
  }
  return <span data-testid="healthy-child">Healthy child content</span>;
}

describe('regression/CAB-3097 shared ErrorBoundary operational logging', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('logs a fixed event without error details or component stack, renders default fallback, and forwards onError arguments', () => {
    const syntheticError = new Error('synthetic-render-failure-marker-4815');
    const onError = vi.fn();

    render(
      <ErrorBoundary onError={onError}>
        <SyntheticRenderFailure error={syntheticError} />
      </ErrorBoundary>
    );

    // Default graphical fallback is displayed instead of the failing child or raw error message
    expect(screen.getByText('Something went wrong')).toBeInTheDocument();
    expect(screen.getByText('Something went wrong. Please try again later.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Try Again/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Go Home/i })).toBeInTheDocument();
    expect(screen.queryByTestId('healthy-child')).not.toBeInTheDocument();
    expect(screen.queryByText(/synthetic-render-failure-marker-4815/)).not.toBeInTheDocument();

    // Console output from ErrorBoundary is limited to the single fixed operational event
    const boundaryCalls = vi
      .mocked(console.error)
      .mock.calls.filter(
        (args) => typeof args[0] === 'string' && args[0].startsWith('[ErrorBoundary]')
      );
    expect(boundaryCalls).toHaveLength(1);
    expect(boundaryCalls[0]).toEqual(['[ErrorBoundary] Render error captured']);

    const serializedBoundaryArgs = boundaryCalls.flat().map((arg) => String(arg));
    expect(serializedBoundaryArgs.join(' ')).not.toContain('synthetic-render-failure-marker-4815');
    expect(serializedBoundaryArgs.join(' ')).not.toContain('SyntheticRenderFailure');

    // onError callback still receives the original error and React errorInfo
    expect(onError).toHaveBeenCalledTimes(1);
    const [caughtError, errorInfo] = onError.mock.calls[0];
    expect(caughtError).toBe(syntheticError);
    expect(errorInfo).toEqual(
      expect.objectContaining({
        componentStack: expect.stringContaining('SyntheticRenderFailure'),
      })
    );
  });

  it('renders a custom graphical fallback while keeping fixed console output and onError arguments', () => {
    const syntheticError = new Error('synthetic-custom-fallback-marker-1623');
    const onError = vi.fn();

    render(
      <ErrorBoundary
        fallback={<div data-testid="custom-fallback">Custom fallback view</div>}
        onError={onError}
      >
        <SyntheticRenderFailure error={syntheticError} />
      </ErrorBoundary>
    );

    expect(screen.getByTestId('custom-fallback')).toHaveTextContent('Custom fallback view');
    expect(screen.queryByTestId('healthy-child')).not.toBeInTheDocument();

    const boundaryCalls = vi
      .mocked(console.error)
      .mock.calls.filter(
        (args) => typeof args[0] === 'string' && args[0].startsWith('[ErrorBoundary]')
      );
    expect(boundaryCalls).toEqual([['[ErrorBoundary] Render error captured']]);

    expect(onError).toHaveBeenCalledTimes(1);
    expect(onError).toHaveBeenCalledWith(
      syntheticError,
      expect.objectContaining({
        componentStack: expect.stringContaining('SyntheticRenderFailure'),
      })
    );
  });

  it('renders children normally without console events or onError calls when no error is thrown', () => {
    const onError = vi.fn();

    render(
      <ErrorBoundary onError={onError}>
        <SyntheticRenderFailure />
      </ErrorBoundary>
    );

    expect(screen.getByTestId('healthy-child')).toHaveTextContent('Healthy child content');
    expect(onError).not.toHaveBeenCalled();

    const boundaryCalls = vi
      .mocked(console.error)
      .mock.calls.filter(
        (args) => typeof args[0] === 'string' && args[0].startsWith('[ErrorBoundary]')
      );
    expect(boundaryCalls).toHaveLength(0);
  });
});

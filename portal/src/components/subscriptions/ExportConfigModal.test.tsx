import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { ExportConfigModal } from './ExportConfigModal';
import type { MCPSubscription } from '../../types';

const mockSubscription: MCPSubscription = {
  id: 'sub-1',
  tenant_id: 'tenant-1',
  user_id: 'user-1',
  tool_id: 'Weather Tool',
  status: 'active',
  plan: 'basic',
  created_at: '2026-01-15T10:00:00Z',
  expires_at: null,
  api_key_prefix: 'stoa_sk_1234',
};

const defaultProps = {
  subscription: mockSubscription,
  isOpen: true,
  onClose: vi.fn(),
};

function renderModal(props: Partial<typeof defaultProps> = {}) {
  return render(
    <MemoryRouter>
      <ExportConfigModal {...defaultProps} {...props} />
    </MemoryRouter>
  );
}

function renderReadyModal() {
  renderModal();
  fireEvent.change(screen.getByLabelText('Client ID'), { target: { value: 'my-client' } });
  fireEvent.change(screen.getByLabelText('Client Secret'), { target: { value: 'example' } });
  return screen.getByRole('button', { name: 'Copy' });
}

describe('ExportConfigModal', () => {
  const writeText = vi.fn<Clipboard['writeText']>();

  beforeEach(() => {
    vi.clearAllMocks();
    writeText.mockReset().mockResolvedValue(undefined);
    vi.stubGlobal('navigator', { clipboard: { writeText } });
    return () => vi.unstubAllGlobals();
  });

  it('should return null when not open', () => {
    const { container } = renderModal({ isOpen: false });
    expect(container.firstChild).toBeNull();
  });

  it('should render modal title', () => {
    renderModal();
    expect(screen.getByText('Export MCP Config')).toBeInTheDocument();
  });

  it('should show tool info', () => {
    renderModal();
    expect(screen.getByText('Weather Tool')).toBeInTheDocument();
  });

  it('should show OAuth2 credential fields', () => {
    renderModal();
    expect(screen.getByText('Client ID')).toBeInTheDocument();
    expect(screen.getByText('Client Secret')).toBeInTheDocument();
  });

  it('should show validation warning when fields empty', () => {
    renderModal();
    expect(screen.getByText(/Don't have credentials/)).toBeInTheDocument();
  });

  it('should generate config preview when both OAuth2 fields filled', () => {
    renderReadyModal();
    expect(screen.getByText('Config ready to download!')).toBeInTheDocument();
    expect(screen.getByText('Configuration Preview')).toBeInTheDocument();
  });

  it('should copy config to clipboard', async () => {
    fireEvent.click(renderReadyModal());
    expect(await screen.findByText('Copied!')).toBeInTheDocument();
    expect(writeText).toHaveBeenCalledOnce();
  });

  it('handles clipboard rejection when exporting config', async () => {
    writeText.mockRejectedValueOnce(new Error('example'));
    const copy = renderReadyModal();
    fireEvent.click(copy);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/Download/);
    expect(alert).not.toHaveTextContent(/my-client|example/);
    expect(screen.getByRole('button', { name: 'Download' })).toBeEnabled();

    fireEvent.click(copy);
    expect(await screen.findByText('Copied!')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('handles clipboard failure after a successful copy', async () => {
    const copy = renderReadyModal();
    fireEvent.click(copy);
    expect(await screen.findByText('Copied!')).toBeInTheDocument();

    writeText.mockRejectedValueOnce(new Error('Copy failed'));
    fireEvent.click(copy);
    expect(screen.queryByText('Copied!')).not.toBeInTheDocument();
    expect(await screen.findByRole('alert')).toHaveTextContent(/Download/);
  });

  it('handles clipboard unavailability and clears the alert on close', async () => {
    vi.stubGlobal('navigator', {});
    fireEvent.click(renderReadyModal());
    expect(await screen.findByRole('alert')).toHaveTextContent(/Download/);

    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('should disable Copy/Download when no valid config', () => {
    renderModal();
    const copyBtn = screen.getByText('Copy').closest('button');
    const downloadBtn = screen.getByText('Download').closest('button');
    expect(copyBtn).toBeDisabled();
    expect(downloadBtn).toBeDisabled();
  });

  it('should call onClose and clear fields on close', () => {
    renderModal();
    fireEvent.click(screen.getByText('Close'));
    expect(defaultProps.onClose).toHaveBeenCalled();
  });

  it('should show instructions', () => {
    renderModal();
    expect(screen.getByText('How to use')).toBeInTheDocument();
  });
});

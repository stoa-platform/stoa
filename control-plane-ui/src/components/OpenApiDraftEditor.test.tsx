import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../test/helpers';
import { OpenApiDraftEditor } from './OpenApiDraftEditor';

const info = { title: 'Orders', version: '2.1', description: 'Manage orders' };

function setup(metadata = info, hasSpec = false) {
  const onGenerate = vi.fn();
  renderWithProviders(
    <OpenApiDraftEditor info={metadata} hasSpec={hasSpec} onGenerate={onGenerate} />
  );
  fireEvent.click(screen.getByText('Visual OpenAPI editor'));
  return onGenerate;
}

function change(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

function generate() {
  fireEvent.click(screen.getByRole('button', { name: 'Generate specification' }));
}

describe('OpenApiDraftEditor', () => {
  it('groups operations by path and omits removed endpoints', () => {
    const onGenerate = setup();
    change('Path 1', '/unused');
    fireEvent.click(screen.getByText('Add endpoint'));
    change('Path 2', '/orders');
    change('Summary 2', 'List orders');
    fireEvent.click(screen.getByLabelText('Remove endpoint 1'));
    fireEvent.click(screen.getByText('Add endpoint'));
    change('Method 2', 'POST');
    change('Path 2', '/orders');
    change('Summary 2', 'Place order');
    generate();

    const responses = { '200': { description: expect.any(String) } };
    expect(JSON.parse(onGenerate.mock.calls[0][0])).toEqual({
      openapi: '3.0.3',
      info,
      paths: {
        '/orders': {
          get: { summary: 'List orders', responses },
          post: { summary: 'Place order', responses },
        },
      },
    });
  });

  it.each(['title', 'version', 'description'])('rejects blank %s', (field) => {
    const onGenerate = setup({ ...info, [field]: '  ' });
    change('Path 1', '/orders');
    generate();
    expect(screen.getByRole('alert')).toHaveTextContent(/basic information/i);
    expect(onGenerate).not.toHaveBeenCalled();
  });

  it.each(['/', "/Az09._~!$&'()*+,;=:@-//%2F%af/"])('preserves literal path "%s"', (path) => {
    const onGenerate = setup();
    change('Path 1', path);
    generate();
    expect(Object.keys(JSON.parse(onGenerate.mock.calls[0][0]).paths)).toEqual([path]);
  });

  it.each(['', 'orders', '/{id}', '/id}', '/a b', '/a ', '/a?b', '/a#b', '/%', '/%2', '/%2G'])(
    'rejects invalid path "%s"',
    (path) => {
      const onGenerate = setup();
      change('Path 1', path);
      generate();
      expect(screen.getByRole('alert')).toHaveTextContent(/literal path/i);
      expect(onGenerate).not.toHaveBeenCalled();
    }
  );

  it('rejects duplicate operations', () => {
    const onGenerate = setup();
    change('Path 1', '/orders');
    fireEvent.click(screen.getByText('Add endpoint'));
    change('Path 2', '/orders');
    generate();
    expect(screen.getByRole('alert')).toHaveTextContent('Duplicate endpoint GET /orders');
    expect(onGenerate).not.toHaveBeenCalled();
  });

  it('requires confirmation to replace existing content', ({ onTestFinished }) => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true);
    onTestFinished(() => confirm.mockRestore());
    const onGenerate = setup(info, true);
    change('Path 1', '/orders');
    generate();
    expect(onGenerate).not.toHaveBeenCalled();
    generate();
    expect(onGenerate).toHaveBeenCalledOnce();
  });
});

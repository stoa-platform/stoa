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

describe('Visual operation details', () => {
  function click(name: string) {
    fireEvent.click(screen.getByText(name));
  }

  function preview() {
    return JSON.parse(screen.getByTestId('api-draft-paths').textContent!);
  }

  it('updates both previews as endpoints change and only applies the draft on generation', () => {
    const onGenerate = setup();
    click('Live preview');
    change('Path 1', '/old');
    change('Summary 1', 'Find orders');
    expect(preview()['/old'].get.summary).toBe('Find orders');
    change('Path 1', '/orders');
    change('Method 1', 'POST');
    change('Summary 1', 'Create order');
    change('Description 1', 'Saves the order.');
    click('Add endpoint');
    change('Path 2', '/other');
    expect(preview()).toHaveProperty('/other');
    fireEvent.click(screen.getByLabelText('Remove endpoint 2'));
    expect(screen.getByTestId('api-draft-preview')).toHaveTextContent(
      'POST /orders — Create order'
    );
    expect(Object.keys(preview())).toEqual(['/orders']);
    expect(preview()['/orders'].post.description).toBe('Saves the order.');
    expect(onGenerate).not.toHaveBeenCalled();
    generate();
    expect(JSON.parse(onGenerate.mock.calls[0][0]).paths).toEqual(preview());
  });

  it('keeps parameters and examples scoped to the operation when another row is removed', () => {
    const onGenerate = setup();
    change('Path 1', '/orders');
    click('Add parameter');
    change('Name', 'price');
    change('Type', 'number');
    change('Example', '12.5');
    click('Add endpoint');
    change('Path 2', '/orders');
    change('Method 2', 'POST');
    fireEvent.click(screen.getAllByText('Request and responses')[1]);
    fireEvent.change(screen.getAllByLabelText('Request example (JSON)')[1], {
      target: { value: '{"price":12.5}' },
    });
    click('Live preview');
    expect(preview()['/orders'].get.parameters[0].example).toBe(12.5);
    expect(preview()['/orders'].get.requestBody).toBeUndefined();
    fireEvent.click(screen.getByLabelText('Remove endpoint 1'));
    generate();
    const operations = JSON.parse(onGenerate.mock.calls[0][0]).paths['/orders'];
    expect(operations.get).toBeUndefined();
    expect(operations.post.parameters).toBeUndefined();
    expect(operations.post.requestBody.content['application/json'].example).toEqual({
      price: 12.5,
    });
  });

  it('edits typed parameters and requires matching path parameters', () => {
    const onGenerate = setup();
    change('Path 1', '/orders/{id}');
    click('Add parameter');
    change('Name', 'id');
    change('Location', 'path');
    expect(screen.getByLabelText('Required')).toBeChecked();
    expect(screen.getByLabelText('Required')).toBeDisabled();
    change('Type', 'integer');
    change('Example', '42');
    click('Add parameter');
    const edit = (label: string, value: string) =>
      fireEvent.change(screen.getAllByLabelText(label)[1], { target: { value } });
    edit('Name', 'detailed');
    edit('Type', 'boolean');
    edit('Example', 'false');
    click('Live preview');
    const params = () => preview()['/orders/{id}'].get.parameters;
    expect(params()[1]).toMatchObject({ in: 'query', required: false, example: false });
    edit('Location', 'header');
    edit('Name', 'X-Detail');
    fireEvent.click(screen.getAllByLabelText('Required')[1]);
    expect(params()[1]).toMatchObject({ name: 'X-Detail', in: 'header', required: true });
    fireEvent.click(screen.getAllByText('Remove parameter')[1]);
    generate();
    expect(JSON.parse(onGenerate.mock.calls[0][0]).paths['/orders/{id}'].get.parameters).toEqual([
      { name: 'id', in: 'path', schema: { type: 'integer' }, required: true, example: 42 },
    ]);
    click('Remove parameter');
    generate();
    expect(screen.getByRole('alert')).toHaveTextContent('id');
    expect(onGenerate).toHaveBeenCalledOnce();
  });

  it('edits and clears JSON examples and supports multiple response codes', () => {
    const onGenerate = setup();
    change('Method 1', 'POST');
    change('Path 1', '/orders');
    click('Live preview');
    click('Request and responses');
    const operation = () => preview()['/orders'].post;
    change('Request example (JSON)', '{"items":[]}');
    expect(operation().requestBody.content['application/json'].example).toEqual({ items: [] });
    change('Request example (JSON)', '{"items":[1]}');
    change('Status code', '201');
    change('Response example (JSON)', '{"id":42}');
    expect(operation().responses['201'].content['application/json'].example).toEqual({ id: 42 });
    change('Response example (JSON)', '[42]');
    click('Add response');
    fireEvent.change(screen.getAllByLabelText('Status code')[1], { target: { value: '409' } });
    expect(Object.keys(operation().responses)).toEqual(['201', '409']);
    fireEvent.click(screen.getAllByText('Remove response')[1]);
    generate();
    const saved = JSON.parse(onGenerate.mock.calls[0][0]).paths['/orders'].post;
    expect(saved).toEqual(operation());
    expect(saved.responses['201'].content['application/json'].example).toEqual([42]);
    expect(saved.requestBody.content['application/json'].example).toEqual({ items: [1] });
    change('Request example (JSON)', '');
    change('Response example (JSON)', '');
    expect(operation()).not.toHaveProperty('requestBody');
    expect(operation().responses['201']).not.toHaveProperty('content');
  });

  it.each([
    ['Request example (JSON)', '{', /request.*JSON/i],
    ['Response example (JSON)', 'no', /response.*JSON/i],
    ['Status code', '600', /status code/i],
  ] as const)('blocks invalid %s without leaving stale preview JSON', (label, value, message) => {
    const onGenerate = setup();
    change('Path 1', '/orders');
    click('Live preview');
    click('Request and responses');
    change(label, value);
    expect(screen.queryByTestId('api-draft-paths')).toBeNull();
    generate();
    expect(screen.getByRole('alert')).toHaveTextContent(message);
    expect(onGenerate).not.toHaveBeenCalled();
  });

  it('rejects mismatched path names, invalid typed values and duplicate entries', () => {
    const onGenerate = setup();
    change('Path 1', '/orders');
    click('Add parameter');
    change('Name', 'limit');
    change('Location', 'path');
    generate();
    expect(screen.getByRole('alert')).toHaveTextContent(/limit/);
    change('Location', 'query');
    change('Type', 'integer');
    change('Example', '1.2');
    expect(screen.getByRole('alert')).toHaveTextContent(/integer/);
    change('Example', '1');
    click('Add parameter');
    fireEvent.change(screen.getAllByLabelText('Name')[1], { target: { value: 'limit' } });
    expect(screen.getByRole('alert')).toHaveTextContent(/duplicate parameter/i);
    fireEvent.click(screen.getAllByText('Remove parameter')[1]);
    click('Request and responses');
    click('Add response');
    fireEvent.change(screen.getAllByLabelText('Status code')[1], { target: { value: '200' } });
    expect(screen.getByRole('alert')).toHaveTextContent(/duplicate response/i);
    expect(onGenerate).not.toHaveBeenCalled();
  });
});

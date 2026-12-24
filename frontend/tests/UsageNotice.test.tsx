import { afterEach, expect, mock, test } from 'bun:test';

const { UsageNotice } = await import('../src/components/UsageNotice');
const { createRoot } = await import('react-dom/client');
const { act } = await import('react');

const originalFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = originalFetch;
});

async function render(response: () => Response, showRemaining = false): Promise<string> {
  globalThis.fetch = mock(async () => response()) as unknown as typeof fetch;
  const container = document.createElement('div');
  const root = createRoot(container);
  await act(async () => {
    root.render(<UsageNotice showRemaining={showRemaining} />);
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  const html = container.innerHTML;
  await act(async () => root.unmount());
  return html;
}

const json = (body: unknown) => () => new Response(JSON.stringify(body), { status: 200 });

test('shows the server message when the share is low', async () => {
  const html = await render(json({ level: 'low', remaining: 3, message: 'You have 3 chat messages left' }));
  expect(html).toContain('You have 3 chat messages left');
  expect(html).toContain('usage-notice-low');
});

test('stays quiet with plenty left, unless asked for the count', async () => {
  const usage = { level: 'ok', remaining: 42, message: null };
  expect(await render(json(usage))).toBe('');
  expect(await render(json(usage), true)).toContain('42 messages left today');
});

test('shows nothing when the server cannot answer', async () => {
  expect(await render(() => new Response('', { status: 500 }), true)).toBe('');
});

import { describe, it, expect } from 'vitest';
import { screen } from '@testing-library/react';
import { renderWithProviders } from '../../test/helpers';
import { MarketplaceCard } from '../../components/marketplace/MarketplaceCard';
import { makeItem } from '../../components/marketplace/__tests__/marketplaceItem';
import type { MarketplaceItem } from '../../types';

function expectHiddenIcons(link: HTMLElement, count: number) {
  const icons = link.querySelectorAll('svg');
  expect(icons).toHaveLength(count);
  icons.forEach((icon) => expect(icon).toHaveAttribute('aria-hidden', 'true'));
}

describe('regression/marketplace-card-icons', () => {
  it.each(['OAuth2', 'mTLS', 'API Key', 'Basic'])(
    'keeps %s and the endpoint count in the API link name while hiding decorative icons',
    (authType) => {
      renderWithProviders(
        <MarketplaceCard
          item={makeItem({
            id: 'api-abc',
            type: 'api',
            api: { id: 'abc', authType, endpointCount: 2 } as MarketplaceItem['api'],
          })}
        />
      );

      const link = screen.getByRole('link');
      expect(link).toHaveAttribute('href', '/apis/abc');
      expect(link).toHaveAccessibleName(
        new RegExp(`API Test API Display .* ${authType} *2 endpoints`)
      );
      expectHiddenIcons(link, 4);
    }
  );

  it('keeps the tool count in the MCP server link name while hiding decorative icons', () => {
    renderWithProviders(
      <MarketplaceCard
        item={makeItem({
          id: 'mcp-xyz',
          type: 'mcp-server',
          mcpServer: { id: 'xyz', tools: [{ name: 'search' }] } as MarketplaceItem['mcpServer'],
        })}
      />
    );

    const link = screen.getByRole('link');
    expect(link).toHaveAttribute('href', '/servers/xyz');
    expect(link).toHaveAccessibleName(/AI Tool Test API Display .* 1 tool/);
    expectHiddenIcons(link, 3);
  });
});

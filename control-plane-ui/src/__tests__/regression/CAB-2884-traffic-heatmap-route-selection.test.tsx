import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { TrafficHeatmap } from '../../pages/CallFlow/components/TrafficHeatmap';

const ordersRoute = '/orders';
const customersRoute = '/customers';
const heatmapData = {
  routes: [ordersRoute, customersRoute],
  cells: [
    { hour: 9, route: ordersRoute, value: 12 },
    { hour: 9, route: customersRoute, value: 5 },
  ],
};

describe('regression/CAB-2884 TrafficHeatmap route selection', () => {
  it.each([
    { action: 'clears the active route', clickedRoute: ordersRoute, expectedRoute: '' },
    { action: 'switches routes', clickedRoute: customersRoute, expectedRoute: customersRoute },
  ])('$action on the next row click', async ({ clickedRoute, expectedRoute }) => {
    const user = userEvent.setup();
    const onCellClick = vi.fn();
    const { rerender } = render(<TrafficHeatmap {...heatmapData} onCellClick={onCellClick} />);

    await user.click(screen.getByText(ordersRoute));

    expect(onCellClick.mock.calls).toEqual([[ordersRoute]]);

    rerender(
      <TrafficHeatmap {...heatmapData} activeRoute={ordersRoute} onCellClick={onCellClick} />
    );
    await user.click(screen.getByText(clickedRoute));

    expect(onCellClick.mock.calls).toEqual([[ordersRoute], [expectedRoute]]);
  });
});

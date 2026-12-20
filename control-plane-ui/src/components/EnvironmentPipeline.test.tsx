import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ArrowRight, CheckCircle, Circle } from 'lucide-react';
import { EnvironmentPipeline } from './EnvironmentPipeline';

describe('EnvironmentPipeline', () => {
  it.each([
    { mode: 'default', compact: undefined, iconCount: 5 },
    { mode: 'compact', compact: true, iconCount: 2 },
  ])(
    'shows DEV, STG, and PROD with arrows between them in $mode mode',
    ({ compact, iconCount }) => {
      const { container: reference } = render(<ArrowRight />);
      const [arrowIcon] = reference.querySelectorAll('svg');
      const { container } = render(
        <EnvironmentPipeline deployed_dev deployed_staging compact={compact} />
      );

      const stages = screen.getAllByText(/^(DEV|STG|PROD)$/);
      expect(stages.map((stage) => stage.textContent)).toEqual(['DEV', 'STG', 'PROD']);
      stages.forEach((stage) => expect(stage).toBeVisible());

      const icons = Array.from(container.querySelectorAll('svg'));
      expect(icons).toHaveLength(iconCount);
      const arrows = icons.filter((icon) => icon.innerHTML === arrowIcon.innerHTML);
      expect(arrows).toHaveLength(2);

      const [dev, staging, prod] = stages;
      const [firstArrow, secondArrow] = arrows;
      expect(dev).toAppearBefore(firstArrow);
      expect(firstArrow).toAppearBefore(staging);
      expect(staging).toAppearBefore(secondArrow);
      expect(secondArrow).toAppearBefore(prod);
    }
  );

  it('shows the deployed check and empty circles, defaulting PROD to undeployed', () => {
    const { container: reference } = render(
      <>
        <CheckCircle />
        <Circle />
      </>
    );
    const [checkIcon, emptyIcon] = reference.querySelectorAll('svg');
    render(<EnvironmentPipeline deployed_dev deployed_staging={false} />);

    expect(screen.getByText('DEV').parentElement?.querySelector('svg')?.innerHTML).toBe(
      checkIcon.innerHTML
    );
    expect(screen.getByText('STG').parentElement?.querySelector('svg')?.innerHTML).toBe(
      emptyIcon.innerHTML
    );
    expect(screen.getByText('PROD').parentElement?.querySelector('svg')?.innerHTML).toBe(
      emptyIcon.innerHTML
    );
  });
});

/**
 * API Card Component
 *
 * Displays an API in the catalog grid view.
 * Optimized with React.memo to prevent unnecessary re-renders in grid.
 */

import { memo, useMemo } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Tag, Clock, CheckCircle2, Circle } from 'lucide-react';
import type { API } from '../../types';

interface APICardProps {
  api: API;
  onMouseEnter?: () => void;
}

// Move static objects outside component to prevent recreation on each render
const statusColors = {
  published: 'bg-green-100 dark:bg-green-900/30 text-green-800 dark:text-green-400',
  deprecated: 'bg-amber-100 dark:bg-amber-900/30 text-amber-800 dark:text-amber-400',
  draft: 'bg-neutral-100 dark:bg-neutral-700 text-neutral-800 dark:text-neutral-200',
} as const;

// Date formatting options - created once
const dateFormatOptions: Intl.DateTimeFormatOptions = {
  month: 'short',
  day: 'numeric',
  year: 'numeric',
};

export const APICard = memo(function APICard({ api, onMouseEnter }: APICardProps) {
  // Memoize the formatted date to avoid recalculating on each render
  const formattedDate = useMemo(() => {
    if (!api.updatedAt) return '—';
    return new Date(api.updatedAt).toLocaleDateString('en-US', dateFormatOptions);
  }, [api.updatedAt]);

  return (
    <Link
      to={`/apis/${api.id}`}
      onMouseEnter={onMouseEnter}
      className="group bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700 p-6 hover:border-primary-300 dark:hover:border-primary-600 hover:shadow-md transition-all"
    >
      <div className="flex items-start justify-between mb-3">
        <div className="flex-1 min-w-0">
          <h3 className="font-semibold text-neutral-900 dark:text-white group-hover:text-primary-700 dark:group-hover:text-primary-400 transition-colors truncate">
            {api.name}
          </h3>
          <p className="text-sm text-neutral-500 dark:text-neutral-400">v{api.version}</p>
        </div>
        <span className={`px-2 py-1 text-xs font-medium rounded-full ${statusColors[api.status]}`}>
          {api.status}
        </span>
      </div>

      <p className="text-sm text-neutral-600 dark:text-neutral-300 line-clamp-2 mb-4 min-h-[40px]">
        {api.description || 'No description available'}
      </p>

      <div className="flex flex-wrap gap-2 mb-4">
        {api.category && (
          <span className="inline-flex items-center gap-1 px-2 py-1 bg-primary-50 dark:bg-primary-900/30 text-primary-700 dark:text-primary-400 text-xs rounded-full">
            <Tag className="h-3 w-3" />
            {api.category}
          </span>
        )}
        {api.tags?.slice(0, 2).map((tag) => (
          <span
            key={tag}
            className="px-2 py-1 bg-neutral-100 dark:bg-neutral-700 text-neutral-600 dark:text-neutral-300 text-xs rounded-full"
          >
            {tag}
          </span>
        ))}
        {api.tags && api.tags.length > 2 && (
          <span className="px-2 py-1 bg-neutral-100 dark:bg-neutral-700 text-neutral-500 dark:text-neutral-400 text-xs rounded-full">
            +{api.tags.length - 2}
          </span>
        )}
      </div>

      {/* Environment availability badges */}
      {api.deployments && Object.keys(api.deployments).length > 0 && (
        <div className="flex items-center gap-2 mb-3">
          {(['dev', 'staging', 'production'] as const).map((env) => {
            const deployed = api.deployments?.[env];
            return (
              <span
                key={env}
                className={`inline-flex items-center gap-1 px-1.5 py-0.5 text-xs rounded ${
                  deployed
                    ? 'bg-green-50 dark:bg-green-900/20 text-green-700 dark:text-green-400'
                    : 'bg-neutral-50 dark:bg-neutral-700 text-muted'
                }`}
              >
                {deployed ? <CheckCircle2 className="h-3 w-3" /> : <Circle className="h-3 w-3" />}
                {env === 'production' ? 'Prod' : env.charAt(0).toUpperCase() + env.slice(1)}
              </span>
            );
          })}
        </div>
      )}

      <div className="flex items-center justify-between pt-3 border-t border-neutral-100 dark:border-neutral-700">
        <div className="flex items-center text-xs text-neutral-500">
          <Clock className="h-3 w-3 mr-1" />
          {formattedDate}
        </div>
        <span className="inline-flex items-center text-sm font-medium text-primary-600 group-hover:text-primary-700">
          View Details
          <ArrowRight className="h-4 w-4 ml-1 group-hover:translate-x-1 transition-transform" />
        </span>
      </div>
    </Link>
  );
});

export default APICard;

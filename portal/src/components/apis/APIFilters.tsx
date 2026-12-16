/**
 * API Filters Component
 *
 * Search and filter controls for the API catalog.
 */

import { Search, Filter, X } from 'lucide-react';

interface UniverseOption {
  id: string;
  label: string;
}

interface AudienceOption {
  id: string;
  label: string;
}

interface APIFiltersProps {
  search: string;
  onSearchChange: (value: string) => void;
  category: string;
  onCategoryChange: (value: string) => void;
  categories: string[];
  universe: string;
  onUniverseChange: (value: string) => void;
  universes: UniverseOption[];
  audience: string;
  onAudienceChange: (value: string) => void;
  audienceOptions: AudienceOption[];
  isLoading?: boolean;
}

export function APIFilters({
  search,
  onSearchChange,
  category,
  onCategoryChange,
  categories,
  universe,
  onUniverseChange,
  universes,
  audience,
  onAudienceChange,
  audienceOptions,
  isLoading,
}: APIFiltersProps) {
  const clearFilters = () => {
    onSearchChange('');
    onCategoryChange('');
    onUniverseChange('');
    onAudienceChange('');
  };

  const hasFilters = search || category || universe || audience;

  return (
    <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700 p-4 mb-6">
      <div className="flex flex-col sm:flex-row gap-4">
        {/* Search input */}
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted" />
          <input
            aria-label="Search APIs by name or description..."
            type="text"
            placeholder="Search APIs by name or description..."
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
            className="w-full pl-10 pr-4 py-2 border border-neutral-300 dark:border-neutral-600 rounded-lg focus:ring-2 focus:ring-primary-500 focus:border-primary-500 text-sm dark:bg-neutral-800 dark:text-white"
          />
        </div>

        {/* Universe filter (CAB-848) */}
        {universes.length > 0 && (
          <div className="relative sm:w-44">
            <Filter className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted" />
            <select
              aria-label="Universe"
              value={universe}
              onChange={(e) => onUniverseChange(e.target.value)}
              disabled={isLoading}
              className="w-full pl-10 pr-4 py-2 border border-neutral-300 dark:border-neutral-600 rounded-lg focus:ring-2 focus:ring-primary-500 focus:border-primary-500 text-sm appearance-none bg-white dark:bg-neutral-800 dark:text-white cursor-pointer"
            >
              <option value="">All Universes</option>
              {universes.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.label}
                </option>
              ))}
            </select>
          </div>
        )}

        {/* Audience filter (CAB-1323) */}
        {audienceOptions.length > 1 && (
          <div className="relative sm:w-44">
            <Filter className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted" />
            <select
              aria-label="Audience"
              value={audience}
              onChange={(e) => onAudienceChange(e.target.value)}
              disabled={isLoading}
              className="w-full pl-10 pr-4 py-2 border border-neutral-300 dark:border-neutral-600 rounded-lg focus:ring-2 focus:ring-primary-500 focus:border-primary-500 text-sm appearance-none bg-white dark:bg-neutral-800 dark:text-white cursor-pointer"
            >
              <option value="">All Audiences</option>
              {audienceOptions.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.label}
                </option>
              ))}
            </select>
          </div>
        )}

        {/* Category filter */}
        <div className="relative sm:w-48">
          <Filter className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted" />
          <select
            aria-label="Category"
            value={category}
            onChange={(e) => onCategoryChange(e.target.value)}
            disabled={isLoading}
            className="w-full pl-10 pr-4 py-2 border border-neutral-300 dark:border-neutral-600 rounded-lg focus:ring-2 focus:ring-primary-500 focus:border-primary-500 text-sm appearance-none bg-white dark:bg-neutral-800 dark:text-white cursor-pointer"
          >
            <option value="">All Categories</option>
            {categories.map((cat) => (
              <option key={cat} value={cat}>
                {cat}
              </option>
            ))}
          </select>
        </div>

        {/* Clear filters */}
        {hasFilters && (
          <button
            onClick={clearFilters}
            className="inline-flex items-center gap-1 px-3 py-2 text-sm text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors"
          >
            <X className="h-4 w-4" />
            Clear
          </button>
        )}
      </div>

      {/* Active filters */}
      {hasFilters && (
        <div className="flex items-center gap-2 mt-3 pt-3 border-t border-neutral-100 dark:border-neutral-700">
          <span className="text-xs text-neutral-500 dark:text-neutral-400">Active filters:</span>
          {search && (
            <span className="inline-flex items-center gap-1 px-2 py-1 bg-primary-50 dark:bg-primary-900/30 text-primary-700 dark:text-primary-400 text-xs rounded-full">
              Search: "{search}"
              <button
                type="button"
                aria-label="Clear search filter"
                onClick={() => onSearchChange('')}
                className="hover:text-primary-900"
              >
                <X aria-hidden="true" className="h-3 w-3" />
              </button>
            </span>
          )}
          {universe && (
            <span className="inline-flex items-center gap-1 px-2 py-1 bg-primary-50 dark:bg-primary-900/30 text-primary-700 dark:text-primary-400 text-xs rounded-full">
              {universes.find((u) => u.id === universe)?.label || universe}
              <button
                type="button"
                aria-label="Clear universe filter"
                onClick={() => onUniverseChange('')}
                className="hover:text-primary-900"
              >
                <X aria-hidden="true" className="h-3 w-3" />
              </button>
            </span>
          )}
          {audience && (
            <span className="inline-flex items-center gap-1 px-2 py-1 bg-primary-50 dark:bg-primary-900/30 text-primary-700 dark:text-primary-400 text-xs rounded-full">
              {audienceOptions.find((a) => a.id === audience)?.label || audience}
              <button
                type="button"
                aria-label="Clear audience filter"
                onClick={() => onAudienceChange('')}
                className="hover:text-primary-900"
              >
                <X aria-hidden="true" className="h-3 w-3" />
              </button>
            </span>
          )}
          {category && (
            <span className="inline-flex items-center gap-1 px-2 py-1 bg-primary-50 dark:bg-primary-900/30 text-primary-700 dark:text-primary-400 text-xs rounded-full">
              {category}
              <button
                type="button"
                aria-label="Clear category filter"
                onClick={() => onCategoryChange('')}
                className="hover:text-primary-900"
              >
                <X aria-hidden="true" className="h-3 w-3" />
              </button>
            </span>
          )}
        </div>
      )}
    </div>
  );
}

export default APIFilters;

import { ChevronDown, ChevronRight, Circle, AlertCircle } from 'lucide-react';
import { useState } from 'react';
import type { ToolInputSchema, ToolPropertySchema } from '../../types';

interface ToolSchemaViewerProps {
  schema: ToolInputSchema;
  title?: string;
}

export function ToolSchemaViewer({ schema, title = 'Input Schema' }: ToolSchemaViewerProps) {
  const properties = schema.properties || {};
  const required = schema.required || [];

  if (Object.keys(properties).length === 0) {
    return (
      <div className="text-sm text-neutral-500 dark:text-neutral-400 italic">
        This tool has no input parameters.
      </div>
    );
  }

  return (
    <div className="bg-neutral-50 dark:bg-neutral-900 rounded-lg border border-neutral-200 dark:border-neutral-700">
      <div className="px-4 py-3 border-b border-neutral-200 dark:border-neutral-700">
        <h4 className="text-sm font-medium text-neutral-700 dark:text-neutral-300">{title}</h4>
      </div>
      <div className="p-4 space-y-2">
        {Object.entries(properties).map(([name, prop]) => (
          <PropertyRow
            key={name}
            name={name}
            property={prop}
            isRequired={required.includes(name)}
          />
        ))}
      </div>
    </div>
  );
}

interface PropertyRowProps {
  name: string;
  property: ToolPropertySchema;
  isRequired: boolean;
  depth?: number;
}

function isRequiredChild(parent: ToolPropertySchema | undefined, name: string): boolean {
  if (!parent || !('required' in parent)) return false;
  return Array.isArray(parent.required) && parent.required.includes(name);
}

function PropertyRow({ name, property, isRequired, depth = 0 }: PropertyRowProps) {
  const [isExpanded, setIsExpanded] = useState(false);
  const hasNestedProperties = property.type === 'object' && property.properties;
  const hasItems = property.type === 'array' && property.items;

  const typeColors: Record<string, string> = {
    string: 'text-green-600',
    number: 'text-blue-600',
    integer: 'text-blue-600',
    boolean: 'text-purple-600',
    array: 'text-orange-600',
    object: 'text-pink-600',
  };

  const formatType = (prop: ToolPropertySchema): string => {
    if (prop.type === 'array' && prop.items) {
      return `${prop.items.type}[]`;
    }
    return prop.type;
  };

  return (
    <div className="text-sm" style={{ marginLeft: depth * 16 }}>
      <div
        className={`flex items-start gap-2 py-1.5 ${hasNestedProperties || hasItems ? 'cursor-pointer hover:bg-neutral-100 dark:hover:bg-neutral-800 rounded' : ''}`}
        onClick={() => (hasNestedProperties || hasItems) && setIsExpanded(!isExpanded)}
      >
        {/* Expand/Collapse Icon */}
        {hasNestedProperties || hasItems ? (
          isExpanded ? (
            <ChevronDown className="h-4 w-4 text-muted mt-0.5 flex-shrink-0" />
          ) : (
            <ChevronRight className="h-4 w-4 text-muted mt-0.5 flex-shrink-0" />
          )
        ) : (
          <Circle className="h-2 w-2 text-neutral-300 dark:text-neutral-600 mt-1.5 ml-1 mr-1 flex-shrink-0" />
        )}

        {/* Property Name */}
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <span className="font-mono font-medium text-neutral-900 dark:text-white">{name}</span>
            <span
              className={`font-mono text-xs ${typeColors[property.type] || 'text-neutral-500'}`}
            >
              {formatType(property)}
            </span>
            {isRequired && (
              <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 bg-red-50 dark:bg-red-950/30 text-red-600 dark:text-red-400 text-xs rounded">
                <AlertCircle className="h-3 w-3" />
                required
              </span>
            )}
            {property.enum && (
              <span className="text-xs text-muted">enum: [{property.enum.join(', ')}]</span>
            )}
            {property.default !== undefined && (
              <span className="text-xs text-muted">
                default: {JSON.stringify(property.default)}
              </span>
            )}
          </div>
          {property.description && (
            <p className="text-neutral-500 dark:text-neutral-400 text-xs mt-0.5">
              {property.description}
            </p>
          )}
        </div>
      </div>

      {/* Nested Properties */}
      {isExpanded && hasNestedProperties && (
        <div className="mt-1 pl-2 border-l border-neutral-200 dark:border-neutral-700 ml-2">
          {Object.entries(property.properties!).map(([nestedName, nestedProp]) => (
            <PropertyRow
              key={nestedName}
              name={nestedName}
              property={nestedProp}
              isRequired={isRequiredChild(property, nestedName)}
              depth={depth + 1}
            />
          ))}
        </div>
      )}

      {/* Array Items */}
      {isExpanded && hasItems && property.items?.properties && (
        <div className="mt-1 pl-2 border-l border-neutral-200 dark:border-neutral-700 ml-2">
          <div className="text-xs text-muted mb-1">Array items:</div>
          {Object.entries(property.items.properties).map(([itemName, itemProp]) => (
            <PropertyRow
              key={itemName}
              name={itemName}
              property={itemProp}
              isRequired={isRequiredChild(property.items, itemName)}
              depth={depth + 1}
            />
          ))}
        </div>
      )}
    </div>
  );
}

interface SchemaJsonViewerProps {
  schema: ToolInputSchema;
}

export function SchemaJsonViewer({ schema }: SchemaJsonViewerProps) {
  return (
    <pre className="bg-neutral-900 text-neutral-100 rounded-lg p-4 overflow-x-auto text-xs">
      <code>{JSON.stringify(schema, null, 2)}</code>
    </pre>
  );
}

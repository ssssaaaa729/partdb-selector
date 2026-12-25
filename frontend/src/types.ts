export interface CategoryRef {
  id: number;
  name: string;
  full_path: string;
}

export interface FootprintRef {
  id: number;
  name: string;
  full_path: string;
  parent_id: number | null;
}

export interface ParameterView {
  id: number | null;
  name: string;
  symbol: string | null;
  unit: string | null;
  value_text: string | null;
  value_typ: number | null;
  value_min: number | null;
  value_max: number | null;
  group: string | null;
  display: string;
}

export interface DatasheetLink {
  label: string;
  url: string;
}

export interface LocationStock {
  record_id: number | null;
  part_id: number;
  location_id: number | null;
  location: string;
  amount: number | null;
  origin: 'lots' | 'note';
  stock_state: 'known' | 'unknown' | 'missing' | 'invalid';
  instock_unknown: boolean;
  quantity_unit: 'piece' | 'unsupported' | 'unverified';
}

export interface PartSummary {
  id: number;
  name: string;
  mpn: string;
  description: string;
  manufacturer: string | null;
  category: CategoryRef | null;
  footprint: FootprintRef | null;
  stock: number | null;
  stock_source: 'lots' | 'partdb_total' | 'unknown';
  stock_state: 'known' | 'unknown' | 'mixed' | 'unavailable';
  has_unknown_stock: boolean;
  locations: LocationStock[];
  core_parameters: ParameterView[];
  datasheet_links: DatasheetLink[];
  partdb_url: string | null;
  updated_at: string | null;
}

export interface PartStock {
  id: number;
  stock: number | null;
  stock_source: PartSummary['stock_source'];
  stock_state: PartSummary['stock_state'];
  has_unknown_stock: boolean;
  locations: LocationStock[];
  stock_by_location: LocationStock[];
  location_notes: string[];
  stock_source_loaded_at: string | null;
  stock_stale: boolean;
  stock_revision: string;
  stock_error: string | null;
  stock_write_enabled: boolean;
  stock_write_reason: string | null;
  pending_record_ids: number[];
}

export interface PartDetail extends PartSummary, PartStock {
  parameters: ParameterView[];
  stock_by_location: LocationStock[];
  location_notes: string[];
  manufacturer_url: string | null;
}

export interface CategoryNode {
  id: number;
  name: string;
  parent_id: number | null;
  full_path: string;
  part_count: number;
  children: CategoryNode[];
}

export interface FilterOption {
  value: string;
  label: string;
  count: number;
}

export interface FilterSpec {
  name: string;
  symbol: string | null;
  unit: string | null;
  type: 'range' | 'enum' | 'text';
  options: FilterOption[];
  min: number | null;
  max: number | null;
}

export interface FiltersResponse {
  category_id: number | null;
  parameters: FilterSpec[];
}

export interface FilterCriterion {
  name: string;
  values?: string[];
  min?: number;
  max?: number;
  text?: string;
}

export interface FilterDraft {
  min?: number;
  max?: number;
  values: string[];
  text: string;
}

export type FilterDrafts = Record<string, FilterDraft>;

export interface SearchRequest {
  q?: string;
  category_id?: number | null;
  footprint_id?: number | null;
  in_stock_only?: boolean;
  filters?: FilterCriterion[];
  page?: number;
  page_size?: number;
  sort?: 'name' | 'stock_desc' | 'stock_asc' | 'updated_desc';
}

export interface SearchResponse {
  items: PartSummary[];
  total: number;
  page: number;
  page_size: number;
  stale: boolean;
  source_loaded_at: string | null;
  warnings: string[];
  stock_refresh_needed?: boolean;
  stock_revision?: string;
}

export interface MetaResponse {
  site_title: string;
  demo_mode: boolean;
  partdb_version: string | null;
  source_loaded_at: string | null;
  stale: boolean;
  refreshing: boolean;
  available: boolean;
  counts: {
    parts: number;
    categories: number;
    footprints: number;
  };
  partdb_public_url: string;
  compare_limit: number;
}


export interface StockMovementCommand {
  operation_id: string;
  record_id: number;
  direction: 'take' | 'return';
  quantity: number;
}

export interface StockMovementResult extends StockMovementCommand {
  part_id: number;
  status: 'succeeded' | 'rejected' | 'pending';
  code: string;
  message: string;
  created_at: string;
  updated_at: string;
  location: string | null;
  before_amount: number | null;
  after_amount: number | null;
  stock: PartStock | null;
  confirmed_amount?: number | null;
  target_observed_at?: string | null;
  part_name?: string | null;
}

export interface StockHistoryItem extends StockMovementResult {
  part_name: string | null;
}

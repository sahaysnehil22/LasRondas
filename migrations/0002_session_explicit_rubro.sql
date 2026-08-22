alter table sessions
  add column if not exists explicit_selected_rubro rubro_type;

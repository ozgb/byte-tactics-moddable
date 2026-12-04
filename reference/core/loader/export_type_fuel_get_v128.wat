(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (global (export "g_word") i32 (i32.const 4112))
  (func (export "noop"))
  (func (export "__fuel_set") (param i64))
  (func (export "__fuel_get") (result v128) (v128.const i32x4 0 0 0 0)))

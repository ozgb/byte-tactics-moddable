(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (func (export "f") (param i32) (result i32)
    (i32.trunc_sat_f32_s (f32.const 1e10))))

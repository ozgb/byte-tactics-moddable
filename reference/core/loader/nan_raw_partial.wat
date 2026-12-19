(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (func (export "add32") (param i32 i32) (result i32) (local f32)
    local.get 0
    f32.reinterpret_i32
    local.get 1
    f32.reinterpret_i32
    f32.add
    local.tee 2
    f32.const nan
    local.get 2
    local.get 2
    f32.eq
    select
    i32.reinterpret_f32)
  (func (export "sqrt64") (param i32 i32)
    (f64.store (local.get 0) (f64.sqrt (f64.convert_i32_s (local.get 1))))))

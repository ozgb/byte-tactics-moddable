(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (func (export "lanes") (result i32)
    (i32x4.extract_lane 0 (i32x4.relaxed_trunc_f64x2_s_zero (v128.const f64x2 1 2)))))

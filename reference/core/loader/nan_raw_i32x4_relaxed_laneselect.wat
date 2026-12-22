(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (func (export "lanes") (result i32)
    (i32x4.extract_lane 0 (i32x4.relaxed_laneselect (v128.const i32x4 1 2 3 4) (v128.const i32x4 5 6 7 1) (v128.const i32x4 2 3 4 5)))))

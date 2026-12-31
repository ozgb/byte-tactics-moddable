(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (global $g i32 (i32.add (i32.const 1) (i32.const 2)))
  (func (export "f") (param i32) (result i32)
    (global.get $g))
  (func (export "g") (param f32) (result f32)
    (f32.add (local.get 0) (local.get 0))))

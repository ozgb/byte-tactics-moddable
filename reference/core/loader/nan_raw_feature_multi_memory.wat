(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (memory $m 1)
  (func (export "f") (param i32) (result i32)
    (i32.load $m (local.get 0)))
  (func (export "g") (param f32) (result f32)
    (f32.add (local.get 0) (local.get 0))))

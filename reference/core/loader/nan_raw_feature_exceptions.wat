(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (tag $t)
  (func (export "f") (param i32) (result i32)
    (block
      (try_table (catch_all 0)
        (throw $t)))
    (i32.const 5))
  (func (export "g") (param f32) (result f32)
    (f32.add (local.get 0) (local.get 0))))

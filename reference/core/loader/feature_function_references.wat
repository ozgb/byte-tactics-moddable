(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (type $t (func (param i32) (result i32)))
  (func $b (type $t) (local.get 0))
  (elem declare func $b)
  (func (export "f") (param i32) (result i32)
    (call_ref $t (local.get 0) (ref.func $b))))

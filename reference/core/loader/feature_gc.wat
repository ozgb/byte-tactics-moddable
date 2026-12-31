(module
  (import "env" "memory" (memory 1))
  (import "env" "__indirect_function_table" (table 1 funcref))
  (type $s (struct (field i32)))
  (func (export "f") (param i32) (result i32)
    (struct.get $s 0 (struct.new $s (local.get 0)))))

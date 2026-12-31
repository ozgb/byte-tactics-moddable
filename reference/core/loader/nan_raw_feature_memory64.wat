(module
  (memory i64 1)
  (func (export "f") (param i32) (result i32)
    (i32.wrap_i64 (i64.load (i64.const 0))))
  (func (export "g") (param f32) (result f32)
    (f32.add (local.get 0) (local.get 0))))

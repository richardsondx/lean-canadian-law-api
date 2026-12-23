def decodeCase [FromJson α] (required : List String) (input : Json) (run : α → Bool) :
    Except String Json := do
  for key in required do
    let _ ← input.getObjVal? key
  let facts ← fromJson? input
  pure (toJson (run facts))

def decodeValue [FromJson α] (_required : List String) (input : Json) (run : α → Bool) :
    Except String Json := do
  let facts ← fromJson? (← input.getObjVal? "value")
  pure (toJson (run facts))

def conditionSpecs (r : Rule) : List (String × String × List String) :=
-- GENERATED_FIELDS

def evalCondition (r : Rule) (field : String) (input : Json) : Except String Json :=
  match field with
-- GENERATED_CASES
  | _ => .error "Unknown condition"

def variables : CaLaw.Rules.Expr → List String
  | .lit _ => []
  | .var key => [key]
  | .rate _ e => variables e
  | .add a b | .sub a b | .mul a b | .lesser a b | .greater a b | .excess a b =>
      variables a ++ variables b

def encodeRule (moduleName : String) (r : Rule) : Json :=
  Json.mkObj [
    ("id", toJson r.id), ("module", toJson moduleName),
    ("provision", toJson r.provision), ("section", toJson r.sectionLabel),
    ("statement", toJson r.statement), ("quote", toJson r.quote),
    ("conditions", toJson r.conditions), ("actor", toJson r.actor),
    ("kind", toJson (reprStr r.kind)),
    ("overrides", toJson (r.overrides.map fun edge => Json.mkObj [
      ("kind", toJson (reprStr edge.kind)), ("target", toJson edge.target),
      ("target_encoded", toJson edge.targetEncoded), ("words", toJson edge.words),
      ("note", toJson edge.note)])), ("definition_links", toJson r.defLinks),
    ("formula_inputs", toJson (r.formula.map (fun e => (variables e).eraseDups))),
    ("condition_checks", toJson ((conditionSpecs r).map fun (id, typ, fields) =>
      Json.mkObj [("id", toJson id), ("case_type", toJson typ), ("required", toJson fields)]))]

def requireSome (value : Option α) (message : String) : Except String α :=
  match value with
  | some v => .ok v
  | none => .error message

def evaluate (input : Json) : Except String Json := do
  let index ← (← input.getObjVal? "index").getNat?
  let (_, rule) ← requireSome (registry[index]?) "Unknown rule index"
  let check ← (← input.getObjVal? "check").getStr?
  let facts ← input.getObjVal? "facts"
  if check == "formula" then
    let formula ← requireSome rule.formula "Rule has no formula"
    let env ← (variables formula).eraseDups.mapM fun key => do
      let value ← facts.getObjVal? key
      let num ← (← value.getObjVal? "num").getStr?
      let den ← (← value.getObjVal? "den").getStr?
      let num ← requireSome num.toInt? "Invalid numerator"
      let den ← requireSome den.toNat? "Invalid denominator"
      if den == 0 then throw "Denominator must be positive"
      pure (key, (⟨num, den⟩ : Amount))
    let amount := evalExpr env formula
    pure (Json.mkObj [("num", toJson (toString amount.num)), ("den", toJson (toString amount.den))])
  else
    if (conditionSpecs rule).any (fun spec => spec.1 == check) then
      evalCondition rule check facts
    else
      throw "Check unavailable for this rule"

def apiMain (args : List String) : IO Unit := do
  let out ← IO.getStdout
  if args == ["catalog"] then
    out.putStrLn (toJson (registry.map fun (moduleName, r) => encodeRule moduleName r)).compress
  else
    let input ← IO.getStdin
    repeat
      let line ← input.getLine
      if line.isEmpty then break
      let response := match Json.parse line >>= evaluate with
        | .ok result => Json.mkObj [("result", result)]
        | .error error => Json.mkObj [("error", toJson error)]
      out.putStrLn response.compress
      out.flush

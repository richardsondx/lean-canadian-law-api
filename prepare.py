"""Generate the service's Lean registry from a trusted, pinned model checkout."""
import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODEL = ROOT / "model"

def generate(only=None, output='ApiEngine.lean'):
    base = (MODEL / "CaLaw/Rules.lean").read_text()
    imports, registry = [], []
    for path in sorted((MODEL / "CaLaw/Rules").glob("*.lean")):
        if only and path.stem not in only:
            continue
        source = path.read_text()
        namespace = re.search(r"^namespace (\S+)", source, re.M)
        names = re.findall(r"^def (\w+)\s*:\s*(?:CaLaw\.Rules\.)?Rule\s*:=", source, re.M)
        if names:
            module = path.relative_to(MODEL).with_suffix("").as_posix().replace("/", ".")
            imports.append(f"import {module}")
            registry.extend(
                f'("{module}", {namespace[1] + "." if namespace else ""}{name})'
                for name in names
            )
    # Split the literal to keep elaboration depth independent of corpus size.
    definitions, chunks = [], []
    for offset in range(0, len(registry), 80):
        name = f"rules{offset}"
        definitions.append(f"def {name} : Array (String × Rule) := #[\n" +
                           ",\n".join(registry[offset:offset + 80]) + "]")
        chunks.append(name)
    declarations = dict(re.findall(
        r"^(?:structure|inductive) (\w+)\s+where\n((?:[^\n]*\n)*?)(?=^\S|\Z)", base, re.M
    ))
    codecs = {"Ordering": "deriving instance Lean.FromJson for Ordering"}
    def codec(typ):
        if typ in codecs or typ not in declarations:
            return
        for dep in re.findall(r"\b[A-Z]\w*\b", declarations[typ]):
            if dep != typ:
                codec(dep)
        for fact_type in re.findall(r": (\w+) → Bool", declarations[typ]):
            constructors = re.findall(r"\|\s*(\w+)", declarations[fact_type])
            cases = "\n".join(f'    | .{ctor} => v{index}' for index, ctor in enumerate(constructors))
            reads = "\n".join(
                f'    let v{index} ← json.getObjValAs? Bool "{ctor}"'
                for index, ctor in enumerate(constructors)
            )
            codecs[f"{fact_type} → Bool"] = (
                f"instance : Lean.FromJson ({fact_type} → Bool) where\n"
                f"  fromJson? json := do\n{reads}\n    pure (fun fact => match fact with\n{cases})"
            )
        codecs[typ] = f"deriving instance Lean.FromJson for {typ}"

    rule_fields = dict(re.findall(r"^  (\w+) : Option (\w+) := none", declarations["Rule"], re.M))
    direct = {
        condition: (case, fn)
        for fn, case, condition in re.findall(
            r"^def ([\w.]+)\s*\(\w+ : (\w+)\)\s*:\s*(\w+)\s*→\s*Bool",
            base, re.M
        )
    }
    direct.update({
        condition: (case, fn)
        for fn, case, condition in re.findall(
            r"^def ([\w.]+)\s*\(\w+ : (\w+)\)\s*\(\w+ : (\w+)\)\s*:\s*Bool",
            base, re.M
        )
    })
    adapters = {}
    for field, cond in rule_fields.items():
        if cond in direct:
            typ, fn = direct[cond]
            adapters[field] = (typ, f"(r.{field}.map ({fn} facts)).getD false")
    adapters.update({
        field: (typ, f"{fn} r facts")
        for fn, typ, field in re.findall(
            r"^def (evalRule\w+) \(r : Rule\) \(\w+ : ([\w ()]+)\) : Bool :=\n  match r\.(\w+) with",
            base, re.M
        )
    })
    adapters.update({
        "generalPeaceBondCond": (
            "GeneralPeaceBondCase",
            "(r.generalPeaceBondCond.map (fun (route, cond) => GeneralPeaceBondCond.eval facts route cond)).getD false",
        ),
        "personalInjuryBondCond": (
            "PersonalInjuryBondCase",
            "(r.personalInjuryBondCond.map (fun (route, cond) => PersonalInjuryBondCond.eval facts route cond)).getD false",
        ),
    })
    custom = [
        ("commissionCond", "CcSecretCommissionsRelatedOffences", "CommissionFact",
         "evalCommission", True),
        ("trademarkWreckCond", "CcTrademarksWreck", "TrademarkWreckFact",
         "evalTrademarkWreck", True),
        ("dischargeCond", "SentencingDischarge", "CaseFacts", "applies", False),
        ("forgeryCond", "ForgeryDocuments", "Facts", "matchesCase", False),
    ]
    for field, module, typ, fn, is_list in custom:
        namespace = f"CaLaw.Rules.{module}"
        if f"import {namespace}" not in imports:
            continue
        source = (MODEL / f"CaLaw/Rules/{module}.lean").read_text()
        declaration = re.search(rf"^(?:structure|inductive) {typ} where\n(.*?)(?=^\S|\Z)",
                                source, re.M | re.S)
        qualified = f"{namespace}.{typ}"
        declarations[qualified] = declaration[1]
        extra_types = {"dischargeCond": ["ServicePhase"], "forgeryCond": ["Offence"]}
        for extra in extra_types.get(field, []):
            extra_qualified = f"{namespace}.{extra}"
            codecs[extra_qualified] = f"deriving instance Lean.FromJson for {extra_qualified}"
        codecs[qualified] = f"deriving instance Lean.FromJson for {qualified}"
        adapters[field] = (f"List {qualified}" if is_list else qualified,
                           f"{namespace}.{fn} r facts")

    codec("MailPropertyCase")
    codec("MailKeyCopyReading")
    wrappers, fields = [], []
    for field, (typ, call) in adapters.items():
        for token in re.findall(r"\w+", typ):
            codec(token)
        required = re.findall(r"^  (\w+)\s*:", declarations.get(typ, ""), re.M)
        decoder = "decodeCase"
        if not required:
            required = ["value"]
            decoder = "decodeValue"
        keys = ", ".join(f'"{key}"' for key in required)
        wrappers.append(f'  | "{field}" => {decoder} [{keys}] input (fun (facts : {typ}) => {call})')
        fields.append(f'  (if r.{field}.isSome then [("{field}", "{typ}", [{keys}])] else [])')
    wrappers.append(
        '  | "mailPropertyCond" => do\n'
        '    let reading : MailKeyCopyReading ← fromJson? (← input.getObjVal? "reading")\n'
        '    let facts : MailPropertyCase ← fromJson? (← input.getObjVal? "case")\n'
        '    pure (toJson (r.mailPropertyCond.any (MailPropertyCond.eval facts reading)))'
    )
    fields.append('  (if r.mailPropertyCond.isSome then [("mailPropertyCond", "MailPropertyCase with MailKeyCopyReading", ["case", "reading"])] else [])')
    prefix = "\n".join(["import Lean", *imports, "open Lean CaLaw.Rules",
                        "set_option maxRecDepth 8192", "set_option maxHeartbeats 0",
                        *codecs.values(), *definitions,
                        "def registry : Array (String × Rule) := " + " ++ ".join(chunks)])
    engine = (ROOT / "Engine.lean").read_text().replace(
        "-- GENERATED_CASES", "\n".join(wrappers)
    ).replace("-- GENERATED_FIELDS", " ++\n".join(fields))
    (MODEL / output).write_text(prefix + "\n" + engine)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="+")
    parser.add_argument("--output", default="ApiEngine.lean")
    args = parser.parse_args()
    generate(args.only, args.output)

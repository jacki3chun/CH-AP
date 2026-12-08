using Mono.Cecil;
using System.Text.RegularExpressions;
// dump <assembly.dll> <out.txt> : every type with its fields, properties and methods (signatures included)
var asm = AssemblyDefinition.ReadAssembly(args[0]);
var readable = new Regex(@"^[A-Za-z_<>`][A-Za-z0-9_<>`.$|=-]*$");
using var w = new StreamWriter(args[1]);
int types = 0, obf = 0;
foreach (var t in asm.MainModule.GetTypes()) {
    types++; if (!readable.IsMatch(t.Name)) obf++;
    w.WriteLine($"TYPE {t.FullName} : {t.BaseType?.FullName}");
    foreach (var f in t.Fields) w.WriteLine($"  F {f.FieldType.FullName} {f.Name}");
    foreach (var p in t.Properties) w.WriteLine($"  P {p.PropertyType.FullName} {p.Name}");
    foreach (var m in t.Methods) w.WriteLine($"  M {m.ReturnType.FullName} {m.Name}({string.Join(", ", m.Parameters.Select(x => x.ParameterType.FullName))})");
}
Console.WriteLine($"{Path.GetFileName(args[0])}: {types} types, {obf} with obfuscated names");

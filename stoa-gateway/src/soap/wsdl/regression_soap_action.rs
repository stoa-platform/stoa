use super::parse_wsdl;

#[test]
fn regression_soap_action() {
    let wsdl = r#"
<definitions targetNamespace="urn:calculator"
             xmlns="http://schemas.xmlsoap.org/wsdl/"
             xmlns:soap="http://schemas.xmlsoap.org/wsdl/soap/"
             xmlns:tns="urn:calculator">
  <portType name="Calculator">
    <operation name="Add">
      <input message="tns:AddRequest"/>
    </operation>
  </portType>
  <binding name="CalculatorBinding" type="tns:Calculator">
    <operation name="Add">
      <soap:operation soapAction="urn:custom:add"/>
    </operation>
  </binding>
</definitions>"#;

    let service = parse_wsdl(wsdl).expect("should parse");
    assert_eq!(service.operations[0].soap_action, "urn:custom:add");
}

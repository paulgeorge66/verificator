module stable_bus_unit (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       hold,
    output reg  [7:0] data_out
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            data_out <= 8'h00;
        end else if (hold) begin
            data_out <= data_out + 8'h01;
        end else begin
            data_out <= data_out + 8'h02;
        end
    end
endmodule

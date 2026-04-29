module controller_buggy (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       start,
    output reg  [1:0] state,
    output reg  [3:0] count
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state = 2'd0;
            count <= 4'd0;
        end else begin
            case (state)
                2'd0: begin
                    if (start) state <= 2'd1;
                end
                2'd1: begin
                    count <= count + 4'd2;
                    if (count == 4'd3) state <= 2'd2;
                end
            endcase
        end
    end
endmodule
